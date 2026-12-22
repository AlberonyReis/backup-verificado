"""Testes do backup-verificado. Rodar: python3 -m unittest discover -s testes -v
Sem rede e sem root; precisam do `tar` com zstd."""
import contextlib, io, json, os, sqlite3, subprocess, sys, tempfile, time, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import backup_verificado as bv  # noqa: E402


def silencio():
    return contextlib.redirect_stdout(io.StringIO())


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.raiz = os.path.realpath(self._tmp.name)
        self.origem = os.path.join(self.raiz, "servico")
        self.destino = os.path.join(self.raiz, "backups")
        os.makedirs(os.path.join(self.origem, "dados"))
        os.makedirs(os.path.join(self.origem, "cache"))
        with open(os.path.join(self.origem, "dados", "config.txt"), "w") as f:
            f.write("valor=1\n")
        with open(os.path.join(self.origem, "cache", "lixo.bin"), "wb") as f:
            f.write(b"x" * 100)
        os.symlink("dados/config.txt", os.path.join(self.origem, "atalho"))

    def tearDown(self):
        self._tmp.cleanup()

    def cfg(self, **extra):
        c = {"destino": self.destino, "dias": 14,
             "origens": {"servico": [{"caminho": self.origem, "excluir": ["cache"]}]}}
        c.update(extra)
        return c

    def config_arquivo(self, c):
        p = os.path.join(self.raiz, "config.json")
        with open(p, "w") as f:
            json.dump(c, f)
        return p

    def rodar(self, c=None, so=frozenset()):
        with silencio():
            return bv.backup(bv.carregar_config(self.config_arquivo(c or self.cfg())), so)

    def conteudo(self, arq):
        saida = subprocess.run(["tar", "--zstd", "-tf", arq], capture_output=True, text=True, check=True).stdout
        return {l.lstrip("./") for l in saida.split() if l not in ("./",)}

    def banco_wal(self, nome="app.db"):
        """Banco em modo WAL com uma conexão aberta e dados ainda só no -wal."""
        p = os.path.join(self.origem, "dados", nome)
        c = sqlite3.connect(p)
        c.execute("pragma journal_mode=wal")
        c.execute("pragma wal_autocheckpoint=0")
        c.execute("create table t (x)")
        c.executemany("insert into t values (?)", [(i,) for i in range(500)])
        c.commit()
        self.addCleanup(c.close)
        return p, c


class TesteConfig(Base):
    def test_config_valida(self):
        c = bv.carregar_config(self.config_arquivo(self.cfg(origens={"a": ["/etc/hostname"]})))
        self.assertEqual(c["origens"]["a"], [("/etc/hostname", [])])
        self.assertIsNone(c["copia"])

    def test_config_recusa_caminho_relativo(self):
        for ruim in ({"destino": "backups"}, {"copia": "outra"},
                     {"origens": {"a": [{"caminho": "relativo"}]}}, {"origens": {}}, {"dias": 0}, {"dias": True}):
            with self.subTest(ruim=ruim), self.assertRaises(ValueError):
                bv.carregar_config(self.config_arquivo(self.cfg(**ruim)))

    def test_so_com_nome_desconhecido(self):
        with self.assertRaises(ValueError):
            self.rodar(so=frozenset({"nao-existe"}))


class TesteBackup(Base):
    def test_backup_basico_e_exclusao(self):
        final = self.rodar()
        self.assertTrue(final.endswith(".tar.zst"))
        nomes = self.conteudo(final)
        rel = self.origem.lstrip("/")
        self.assertIn(f"{rel}/dados/config.txt", nomes)
        self.assertIn(f"{rel}/atalho", nomes)
        self.assertIn("MANIFESTO.json", nomes)
        self.assertFalse(any("/cache/" in n for n in nomes), "a pasta excluída entrou no backup")
        with silencio():
            self.assertEqual(bv.main(["verificar", final]), 0)

    def test_sqlite_em_wal_com_conexao_aberta(self):
        p, _ = self.banco_wal()
        self.assertTrue(os.path.exists(p + "-wal"))
        final = self.rodar()
        nomes = self.conteudo(final)
        self.assertFalse(any(n.endswith("-wal") or n.endswith("-shm") for n in nomes), "o -wal foi copiado solto")
        with tempfile.TemporaryDirectory() as t:
            subprocess.run(["tar", "-C", t, "--zstd", "-xf", final], check=True)
            copia = os.path.join(t, p.lstrip("/"))
            c = sqlite3.connect(copia)
            self.assertEqual(c.execute("select count(*) from t").fetchone()[0], 500)
            self.assertEqual(c.execute("pragma journal_mode").fetchone()[0], "delete")
            c.close()

    def test_permissoes_do_destino(self):
        final = self.rodar()
        self.assertEqual(os.stat(self.destino).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(final).st_mode & 0o077, 0)

    def test_destino_inseguro_e_recusado(self):
        os.makedirs(self.destino, mode=0o755)
        os.chmod(self.destino, 0o755)
        with self.assertRaises(RuntimeError):
            self.rodar()

    def test_segunda_copia(self):
        copia = os.path.join(self.raiz, "outro-disco")
        final = self.rodar(self.cfg(copia=copia))
        c = os.path.join(copia, os.path.basename(final))
        with open(final, "rb") as a, open(c, "rb") as b:
            self.assertEqual(a.read(), b.read())

    def test_origem_inexistente_falha_mas_o_resto_vai(self):
        c = self.cfg()
        c["origens"]["sumiu"] = [os.path.join(self.raiz, "nao-existe")]
        with silencio(), self.assertRaises(RuntimeError) as e:
            bv.backup(bv.carregar_config(self.config_arquivo(c)))
        self.assertIn("incompleto: sumiu", str(e.exception))
        feitos = [f for f in os.listdir(self.destino) if f.endswith(".tar.zst")]
        self.assertEqual(len(feitos), 1, "o backup das origens boas deveria ter sido guardado")

    def test_todas_as_origens_falham_nao_guarda_vazio(self):
        c = self.cfg(origens={"sumiu": [os.path.join(self.raiz, "nao-existe")]})
        with silencio(), self.assertRaises(RuntimeError) as e:
            bv.backup(bv.carregar_config(self.config_arquivo(c)))
        self.assertIn("nenhuma origem foi copiada: sumiu", str(e.exception))
        self.assertEqual([f for f in os.listdir(self.destino) if "tar" in f], [])

    def test_so_uma_origem(self):
        outra = os.path.join(self.raiz, "outro")
        os.makedirs(outra)
        with open(os.path.join(outra, "a.txt"), "w") as f:
            f.write("a")
        c = self.cfg()
        c["origens"]["outro"] = [outra]
        final = self.rodar(c, so=frozenset({"outro"}))
        nomes = self.conteudo(final)
        self.assertIn(f"{outra.lstrip('/')}/a.txt", nomes)
        self.assertFalse(any(self.origem.lstrip("/") in n for n in nomes))

    def test_apaga_so_os_velhos_e_so_os_dele(self):
        os.makedirs(self.destino, mode=0o700)
        velho = os.path.join(self.destino, "backup_2020-01-01_000000.tar.zst")
        alheio = os.path.join(self.destino, "outra-coisa.tar.zst")
        for p in (velho, alheio):
            open(p, "w").close()
            os.utime(p, (time.time() - 30 * 86400,) * 2)
        self.rodar()
        self.assertFalse(os.path.exists(velho))
        self.assertTrue(os.path.exists(alheio))

    def test_nao_apaga_velhos_se_falhou(self):
        os.makedirs(self.destino, mode=0o700)
        velho = os.path.join(self.destino, "backup_2020-01-01_000000.tar.zst")
        open(velho, "w").close()
        os.utime(velho, (time.time() - 30 * 86400,) * 2)
        c = self.cfg()
        c["origens"]["sumiu"] = [os.path.join(self.raiz, "nao-existe")]
        with silencio(), self.assertRaises(RuntimeError):
            bv.backup(bv.carregar_config(self.config_arquivo(c)))
        self.assertTrue(os.path.exists(velho))


class TesteVerificar(Base):
    def remontar(self, final, mexer):
        """Desmonta o backup, aplica mexer(pasta) e compacta de novo noutro arquivo."""
        with tempfile.TemporaryDirectory() as t:
            subprocess.run(["tar", "-C", t, "--zstd", "-xpf", final], check=True)
            mexer(t)
            novo = os.path.join(self.raiz, "mexido.tar.zst")
            subprocess.run(["tar", "-C", t, "--zstd", "-cpf", novo, "."], check=True)
        return novo

    def test_arquivo_alterado_e_detectado(self):
        final = self.rodar()
        alvo = os.path.join(self.origem.lstrip("/"), "dados", "config.txt")

        def mexer(t):
            with open(os.path.join(t, alvo), "a") as f:
                f.write("adulterado\n")
        with tempfile.TemporaryDirectory() as t, self.assertRaises(RuntimeError) as e:
            bv.verificar(self.remontar(final, mexer), t)
        self.assertIn("restauração diferente", str(e.exception))
        with silencio():
            self.assertEqual(bv.main(["verificar", self.remontar(final, mexer)]), 1)

    def test_arquivo_faltando_e_detectado(self):
        final = self.rodar()
        alvo = os.path.join(self.origem.lstrip("/"), "dados", "config.txt")
        with tempfile.TemporaryDirectory() as t, self.assertRaises(RuntimeError):
            bv.verificar(self.remontar(final, lambda d: os.unlink(os.path.join(d, alvo))), t)

    def test_banco_corrompido_e_detectado(self):
        self.banco_wal()
        final = self.rodar()
        alvo = os.path.join(self.origem.lstrip("/"), "dados", "app.db")

        def mexer(t):
            arq = os.path.join(t, alvo)
            with open(arq, "r+b") as f:          # estraga a 2ª página inteira (raiz da tabela) e refaz o manifesto
                f.seek(4096)
                f.write(b"\xff" * 4096)
            with open(os.path.join(t, "MANIFESTO.json"), "w") as f:
                json.dump(bv.inventario(t), f)
        with tempfile.TemporaryDirectory() as t, self.assertRaises((RuntimeError, sqlite3.DatabaseError)):
            bv.verificar(self.remontar(final, mexer), t)


if __name__ == "__main__":
    unittest.main()
