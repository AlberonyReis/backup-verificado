# backup-verificado

[![testes](https://github.com/AlberonyReis/backup-verificado/actions/workflows/testes.yml/badge.svg)](https://github.com/AlberonyReis/backup-verificado/actions/workflows/testes.yml)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25510166.svg)](https://doi.org/10.5281/zenodo.25510166)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-green.svg)](LICENSE)

🇺🇸 [Read in English](README.en.md)

Backup de pastas e bancos SQLite que **testa a própria restauração** toda vez que roda.
Um arquivo, só biblioteca padrão do Python.

Muita gente faz backup todo dia e só descobre que ele não abre no dia em que precisa. Aqui, cada backup é
desmontado numa pasta temporária e conferido, arquivo por arquivo, antes de ser guardado.

> *English summary: a single-file, stdlib-only backup for folders and SQLite databases that restores every
> archive into a temporary folder and checks it file by file (SHA-256 manifest + SQLite `integrity_check`)
> before keeping it. Docs in Portuguese; see README.en.md.*

## O que ele faz

1. **Copia** as pastas e os arquivos que você listar, mantendo dono, permissões, datas e links simbólicos.
2. **Copia os bancos SQLite do jeito certo:** pela API de backup do SQLite, não copiando o arquivo. Copiar o arquivo
   de um banco enquanto o serviço grava nele pode gerar uma cópia corrompida. A cópia já inclui o que estava no
   `-wal` e vira um arquivo só, e passa por `integrity_check`.
3. **Monta um manifesto** com o SHA-256 de cada arquivo e compacta tudo (`tar` + zstd).
4. **Testa a restauração:** extrai o backup numa pasta temporária, compara cada arquivo com o manifesto e roda
   `integrity_check` em cada banco restaurado. Se algo não bater, o backup não é guardado.
5. **Guarda** o arquivo e, se você quiser, uma **segunda cópia** noutro disco, conferida byte a byte.
6. **Apaga os backups antigos** (padrão: 14 dias), mas **só se tudo deu certo**. Se uma origem falhou, os antigos ficam.

Outros cuidados:
- Um arquivo ruim não impede os outros: ele é registrado no log e a rodada termina como "incompleta".
- Pastas de destino 700 e arquivos 600: os backups costumam ter senhas e tokens.
- Dois backups ao mesmo tempo não se atropelam (trava com `flock`).
- Não segue links simbólicos: guarda o link como link.

📘 **Passo a passo completo, do zero ao backup diário: [manual de instalação](docs/instalacao.md).**

## Requisitos

- Linux, Python 3.11 ou mais novo.
- `tar` com suporte a zstd (no Debian/Ubuntu: `sudo apt install zstd`).

## Como usar

```bash
# 1. baixe o arquivo
sudo install -m 755 backup_verificado.py /usr/local/bin/

# 2. escreva a configuração (veja exemplos/config.exemplo.json)
sudo install -d -m 700 /etc/backup-verificado
sudo nano /etc/backup-verificado/config.json

# 3. rode uma vez
sudo backup_verificado.py backup --config /etc/backup-verificado/config.json

# só algumas origens
sudo backup_verificado.py backup --config /etc/backup-verificado/config.json --so gitea,uptime-kuma

# testar de novo um backup antigo
sudo backup_verificado.py verificar /srv/backups/servicos/backup_2026-12-21_033000.tar.zst
```

Rode como root se as pastas forem de outros usuários (contêineres, por exemplo). Sem root ele funciona, mas os
arquivos restaurados ficam com o seu usuário como dono.

### Configuração

```json
{
  "destino": "/srv/backups/servicos",
  "copia": "/mnt/outro-disco/backups-servicos",
  "dias": 14,
  "origens": {
    "uptime-kuma": [{"caminho": "/srv/apps/uptime-kuma"}],
    "gitea": [{"caminho": "/srv/apps/gitea", "excluir": ["data/queues", "data/indexers", "data/log"]}],
    "configs": ["/etc/fstab", "/home/usuario/.config/meu-app"]
  }
}
```

| Campo | O que é |
|---|---|
| `destino` | pasta dos backups (caminho absoluto). Criada com 700; se já existir, precisa ser 700 e do mesmo usuário. |
| `copia` | opcional: segunda pasta, de preferência noutro disco. |
| `dias` | quantos dias manter (padrão 14). |
| `origens` | nome → lista de caminhos absolutos (pasta ou arquivo). `excluir` aceita padrões (`cache`, `*.log`, `data/tmp`), relativos à pasta. |

### Todo dia, com systemd

Há um `.service` e um `.timer` de exemplo em [`exemplos/`](exemplos/), com proteções (`ProtectSystem=strict`, só o
destino gravável). Copie para `/etc/systemd/system/`, ajuste os caminhos e ligue:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now backup-verificado.timer
journalctl -u backup-verificado -n 30     # resultado da última rodada
```

## Restaurar de verdade

O backup é um `tar` comum com os caminhos completos. Para ver e extrair:

```bash
tar --zstd -tf backup_2026-12-21_033000.tar.zst | less               # ver o conteúdo
mkdir /tmp/restaura && sudo tar -C /tmp/restaura --zstd -xpf backup_2026-12-21_033000.tar.zst
# os arquivos ficam em /tmp/restaura/<caminho original>; pare o serviço antes de copiar de volta
```

## Para mandar à nuvem

O backup não é cifrado: foi feito para ficar em disco local. Para uma cópia fora de casa, use por cima dele uma
ferramenta que cifre, como o [restic](https://restic.net/) (Backblaze B2, S3 etc.), apontando para a pasta `destino`.

## Testes

```bash
python3 -m unittest discover -s testes -v
```

Os testes cobrem, sem rede e sem root: banco em modo WAL com conexão aberta, exclusões, links simbólicos,
permissões, segunda cópia, origem que falha sem perder as outras, limpeza dos antigos, e a verificação pegando
arquivo alterado, arquivo faltando e banco corrompido.

## Licença

[MIT](LICENSE). Contribuições são bem-vindas: veja [CONTRIBUTING.md](CONTRIBUTING.md).
