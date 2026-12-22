#!/usr/bin/python3 -I
"""backup-verificado: backup de pastas e bancos SQLite que testa a própria restauração.

Uso:
  backup_verificado.py backup --config config.json [--so nome,nome]
      copia as origens, compacta (tar + zstd), RESTAURA numa pasta temporária, compara arquivo por
      arquivo com o manifesto, roda integrity_check em cada banco e só então guarda o backup.
  backup_verificado.py verificar <arquivo.tar.zst>
      só a restauração de teste de um backup que já existe.

Bancos SQLite são copiados pela API de backup do SQLite (cópia consistente, incluindo o -wal), mesmo com
o serviço gravando. Só biblioteca padrão do Python; precisa do `tar` com suporte a zstd.
Os backups podem ter segredos: pastas 700 e arquivos 600, do usuário que roda.
Licença MIT. https://github.com/AlberonyReis/backup-verificado
"""
import argparse, datetime, fcntl, fnmatch, hashlib, json, os, shutil, sqlite3, stat, subprocess, sys, tempfile, time

__version__ = "1.0.1"
SQLITE = b"SQLite format 3\0"
PREFIXO = "backup_"
EXTENSAO = ".tar.zst"


def log(*a):
    print("[backup-verificado]", *a, flush=True)


# ---------------------------------------------------------------- configuração

def carregar_config(caminho):
    """Lê e valida o JSON. Devolve dict com destino, copia, dias e origens {nome: [(caminho, [excluir])]}."""
    with open(caminho, encoding="utf-8") as f:
        c = json.load(f)
    if not isinstance(c, dict):
        raise ValueError("a configuração precisa ser um objeto JSON")
    destino = c.get("destino")
    if not isinstance(destino, str) or not os.path.isabs(destino):
        raise ValueError("'destino' precisa ser um caminho absoluto")
    copia = c.get("copia")
    if copia is not None and (not isinstance(copia, str) or not os.path.isabs(copia)):
        raise ValueError("'copia' precisa ser um caminho absoluto (ou ficar de fora)")
    dias = c.get("dias", 14)
    if not isinstance(dias, int) or isinstance(dias, bool) or dias < 1:
        raise ValueError("'dias' precisa ser um número inteiro maior que zero")
    brutas = c.get("origens")
    if not isinstance(brutas, dict) or not brutas:
        raise ValueError("'origens' precisa ser um objeto com pelo menos uma origem")
    origens = {}
    for nome, lista in brutas.items():
        if not isinstance(lista, list) or not lista:
            raise ValueError(f"origem '{nome}': precisa ser uma lista de caminhos")
        itens = []
        for o in lista:
            if isinstance(o, str):
                o = {"caminho": o}
            if not isinstance(o, dict) or not isinstance(o.get("caminho"), str) or not os.path.isabs(o["caminho"]):
                raise ValueError(f"origem '{nome}': cada item precisa de um 'caminho' absoluto")
            excluir = o.get("excluir", [])
            if not isinstance(excluir, list) or not all(isinstance(x, str) for x in excluir):
                raise ValueError(f"origem '{nome}': 'excluir' precisa ser uma lista de textos")
            itens.append((os.path.normpath(o["caminho"]), excluir))
        origens[nome] = itens
    return {"destino": destino, "copia": copia, "dias": dias, "origens": origens}


# ---------------------------------------------------------------- cópia

def pasta_segura(p):
    """Cria com 700; recusa link simbólico ou pasta de outro dono (pode rodar como root)."""
    os.makedirs(p, mode=0o700, exist_ok=True)
    s = os.lstat(p)
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.geteuid() or s.st_mode & 0o077:
        raise RuntimeError(f"{p}: precisa ser pasta 700 do usuário que roda o backup")


def dono(p, s):
    if os.geteuid() == 0:                        # sem root não dá para manter o dono
        os.lchown(p, s.st_uid, s.st_gid)


def excluido(rel, padroes):
    return any(fnmatch.fnmatchcase(rel, x) or rel.startswith(x + "/") for x in padroes) or "__pycache__" in rel.split("/")


def eh_sqlite(p):
    with open(p, "rb") as f:
        return f.read(16) == SQLITE


def integro(p):
    c = sqlite3.connect(f"file:{p}?mode=ro&immutable=1", uri=True)
    try:
        return c.execute("pragma integrity_check").fetchone()[0] == "ok"
    finally:
        c.close()


def copiar_sqlite(de, para, espera=5):
    for tentativa in range(3):
        try:
            o, d = sqlite3.connect(f"file:{de}?mode=ro", uri=True, timeout=30), sqlite3.connect(para)
            try:
                o.backup(d)
                d.execute("pragma journal_mode=delete")      # a cópia vira um arquivo só, sem -wal
            finally:
                d.close(); o.close()
            break
        except sqlite3.OperationalError:
            if tentativa == 2:
                raise
            time.sleep(espera)
    if not integro(para):
        raise RuntimeError(f"{de}: integrity_check da cópia falhou")


def copiar_um(de, para):
    """Copia um item; devolve 'sqlite', 'arquivo', 'link' ou None (socket, fifo etc.)."""
    s = os.lstat(de)
    if stat.S_ISLNK(s.st_mode):
        os.symlink(os.readlink(de), para)
        dono(para, s)
        return "link"
    if not stat.S_ISREG(s.st_mode):
        return None
    if eh_sqlite(de):
        copiar_sqlite(de, para); tipo = "sqlite"
    else:
        fd = os.open(de, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f, open(para, "wb") as g:
            shutil.copyfileobj(f, g)
        tipo = "arquivo"
    dono(para, s)
    os.chmod(para, stat.S_IMODE(s.st_mode))
    os.utime(para, ns=(s.st_atime_ns, s.st_mtime_ns))
    return tipo


def copiar_origem(origem, padroes, base):
    """Copia origem para base/<caminho completo>; devolve a contagem por tipo."""
    n = {"arquivo": 0, "sqlite": 0, "link": 0, "fora": 0, "sumiu": 0}
    ruins = []

    def destino(p):
        return os.path.join(base, p.lstrip("/"))

    def criar_pasta(p):
        s = os.lstat(p); d = destino(p)
        os.makedirs(d, exist_ok=True)
        dono(d, s); os.chmod(d, stat.S_IMODE(s.st_mode) | 0o700)

    def item(p):
        for fim in ("-wal", "-shm", "-journal"):     # já vão dentro da cópia do banco
            if p.endswith(fim) and os.path.isfile(p[:-len(fim)]) and eh_sqlite(p[:-len(fim)]):
                return
        try:
            t = copiar_um(p, destino(p))
            n[t or "fora"] += 1
        except FileNotFoundError:
            n["sumiu"] += 1
        except (OSError, sqlite3.Error, RuntimeError) as e:     # um arquivo ruim não impede os outros
            ruins.append(f"{p}: {type(e).__name__}: {e}")
            if os.path.lexists(destino(p)):
                os.unlink(destino(p))

    def fim():
        for r in ruins:
            log("FALHOU arquivo:", r)
        if not n["arquivo"] + n["sqlite"]:
            raise RuntimeError("nenhum arquivo copiado")
        if ruins:
            raise RuntimeError(f"{len(ruins)} arquivo(s) não copiado(s); o resto foi")

    if not stat.S_ISDIR(os.lstat(origem).st_mode):
        os.makedirs(os.path.dirname(destino(origem)), exist_ok=True)
        item(origem); fim()
        return n

    def erro(e):
        raise e

    for r, ds, fs in os.walk(origem, onerror=erro):
        rel = "" if r == origem else os.path.relpath(r, origem) + "/"
        criar_pasta(r)
        for d in list(ds):
            if excluido(rel + d, padroes):
                ds.remove(d); n["fora"] += 1
            elif os.path.islink(os.path.join(r, d)):
                ds.remove(d); item(os.path.join(r, d))
        for f in fs:
            if excluido(rel + f, padroes):
                n["fora"] += 1
            else:
                item(os.path.join(r, f))
    fim()
    return n


# ---------------------------------------------------------------- manifesto e restauração de teste

def inventario(base):
    """Caminho -> sha256 (ou destino do link), sem o próprio manifesto."""
    inv = {}
    for r, ds, fs in os.walk(base):
        for f in fs + [d for d in ds if os.path.islink(os.path.join(r, d))]:
            p = os.path.join(r, f); rel = os.path.relpath(p, base)
            if rel == "MANIFESTO.json":
                continue
            if os.path.islink(p):
                inv[rel] = "link:" + os.readlink(p)
            else:
                with open(p, "rb") as h:
                    inv[rel] = hashlib.file_digest(h, "sha256").hexdigest()
    return inv


def tar(*args):
    subprocess.run(["tar", *args], check=True, stdin=subprocess.DEVNULL)


def verificar(arq, trabalho):
    """Restaura numa pasta temporária e compara tudo com o manifesto. Devolve (itens, bancos)."""
    with tempfile.TemporaryDirectory(prefix="restaura-", dir=trabalho) as t:
        tar("-C", t, "--zstd", "-xpf", arq)
        with open(os.path.join(t, "MANIFESTO.json")) as f:
            man = json.load(f)
        inv = inventario(t)
        dif = sorted(k for k in set(inv) | set(man) if inv.get(k) != man.get(k))
        if dif:
            raise RuntimeError(f"restauração diferente em {len(dif)} itens, ex.: {dif[:3]}")
        bancos = [p for p in (os.path.join(t, k) for k, v in inv.items() if not v.startswith("link:")) if eh_sqlite(p)]
        ruins = [os.path.relpath(p, t) for p in bancos if not integro(p)]
        if ruins:
            raise RuntimeError(f"bancos com defeito na restauração: {ruins}")
    return len(inv), len(bancos)


def apagar_velhos(pasta, dias, agora=None):
    limite = (agora or time.time()) - dias * 86400
    for f in os.listdir(pasta):
        p = os.path.join(pasta, f)
        if fnmatch.fnmatchcase(f, PREFIXO + "*" + EXTENSAO) and os.lstat(p).st_mtime < limite:
            os.unlink(p); log("apagado (mais de", dias, "dias):", p)


def backup(cfg, so=frozenset()):
    """Faz o backup; devolve o caminho do arquivo final. Levanta erro se algo falhar."""
    destino, copia = cfg["destino"], cfg["copia"]
    desconhecidas = set(so) - set(cfg["origens"])
    if desconhecidas:
        raise ValueError("origem desconhecida em --so: " + ", ".join(sorted(desconhecidas)))
    pasta_segura(destino)
    with open(os.path.join(destino, ".trava"), "w") as trava:
        fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)    # dois backups ao mesmo tempo: o segundo para aqui
        return _backup_travado(cfg, so)


def _backup_travado(cfg, so):
    destino, copia = cfg["destino"], cfg["copia"]
    data = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    falhas = []
    with tempfile.TemporaryDirectory(prefix="monta-", dir=destino) as t:
        for nome, origens in cfg["origens"].items():
            if so and nome not in so:
                continue
            for origem, padroes in origens:
                try:
                    n = copiar_origem(origem, padroes, t)
                    log(f"{nome}: {origem}:", ", ".join(f"{v} {k}" for k, v in n.items() if v) or "vazio")
                except Exception as e:
                    falhas.append(nome); log(f"FALHOU {nome}: {origem}: {type(e).__name__}: {e}")
        inv = inventario(t)
        if not inv:                           # nada copiado: não guarda um backup vazio
            raise RuntimeError("nenhuma origem foi copiada: " + ", ".join(sorted(set(falhas))) if falhas
                               else "nenhuma origem foi copiada")
        with open(os.path.join(t, "MANIFESTO.json"), "w") as f:
            json.dump(inv, f)
        final = os.path.join(destino, f"{PREFIXO}{data}{EXTENSAO}"); parcial = final + ".parcial"
        tar("-C", t, "--zstd", "-cpf", parcial, ".")
    try:
        itens, bancos = verificar(parcial, destino)
    except Exception:
        os.unlink(parcial)
        raise
    os.replace(parcial, final)
    log(f"restauração de teste ok: {itens} itens, {bancos} bancos; {final} ({os.path.getsize(final) / 1e6:.1f} MB)")
    if copia:
        pasta_segura(copia)
        c = os.path.join(copia, os.path.basename(final))
        shutil.copyfile(final, c + ".parcial"); os.replace(c + ".parcial", c)
        with open(final, "rb") as a, open(c, "rb") as b:
            if hashlib.file_digest(a, "sha256").digest() != hashlib.file_digest(b, "sha256").digest():
                raise RuntimeError("segunda cópia diferente do original")
        log("segunda cópia ok:", c)
    if falhas:                                # não apaga os antigos se algo falhou
        raise RuntimeError("incompleto: " + ", ".join(sorted(set(falhas))))
    for p in filter(None, (destino, copia)):
        apagar_velhos(p, cfg["dias"])
    return final


def main(argv=None):
    os.umask(0o077)
    a = argparse.ArgumentParser(prog="backup_verificado.py",
                                description="Backup de pastas e bancos SQLite que testa a própria restauração.")
    a.add_argument("--version", action="version", version=__version__)
    sub = a.add_subparsers(dest="acao", required=True)
    b = sub.add_parser("backup", help="faz o backup e testa a restauração")
    b.add_argument("--config", required=True, help="arquivo JSON (ver exemplos/config.exemplo.json)")
    b.add_argument("--so", default="", help="só estas origens, separadas por vírgula")
    v = sub.add_parser("verificar", help="testa a restauração de um backup existente")
    v.add_argument("arquivo")
    o = a.parse_args(argv)
    try:
        if o.acao == "verificar":
            with tempfile.TemporaryDirectory(prefix="verifica-") as t:
                print("ok: %d itens, %d bancos" % verificar(os.path.abspath(o.arquivo), t))
        else:
            backup(carregar_config(o.config), frozenset(filter(None, o.so.split(","))))
    except Exception as e:
        log("FALHOU:", type(e).__name__, e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
