# backup-verificado

[![tests](https://github.com/AlberonyReis/backup-verificado/actions/workflows/testes.yml/badge.svg)](https://github.com/AlberonyReis/backup-verificado/actions/workflows/testes.yml)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25510166.svg)](https://doi.org/10.5281/zenodo.25510166)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

🇧🇷 [Leia em português](README.md)

A backup tool for folders and SQLite databases that **tests its own restore** every time it runs.
One file, Python standard library only.

Plenty of people back up every day and only find out the backup doesn't open on the day they need it. Here, every
archive is extracted into a temporary folder and checked, file by file, before it is kept.

## What it does

1. **Copies** the folders and files you list, keeping owner, permissions, timestamps and symlinks.
2. **Copies SQLite databases properly:** through SQLite's backup API, not by copying the file. Copying a database
   file while a service writes to it can produce a corrupt copy. The copy includes what was in the `-wal`, becomes a
   single file and goes through `integrity_check`.
3. **Builds a manifest** with the SHA-256 of every file and compresses everything (`tar` + zstd).
4. **Tests the restore:** extracts the archive into a temporary folder, compares every file with the manifest and
   runs `integrity_check` on every restored database. If anything doesn't match, the archive is not kept.
5. **Keeps** the archive and, optionally, a **second copy** on another disk, checked byte by byte.
6. **Deletes old archives** (default: 14 days), **only if everything succeeded**. If a source failed, old ones stay.

Also:
- One bad file doesn't stop the others: it is logged and the run ends as "incomplete".
- Destination folders are 700 and files 600: backups usually contain passwords and tokens.
- Two runs at the same time don't collide (`flock`).
- Symlinks are not followed: they are stored as links.

📘 **Step-by-step installation guide (in Portuguese): [docs/instalacao.md](docs/instalacao.md).**

## Requirements

- Linux, Python 3.11 or newer.
- `tar` with zstd support (Debian/Ubuntu: `sudo apt install zstd`).

## Usage

```bash
sudo install -m 755 backup_verificado.py /usr/local/bin/
sudo install -d -m 700 /etc/backup-verificado
sudo nano /etc/backup-verificado/config.json          # see exemplos/config.exemplo.json

sudo backup_verificado.py backup --config /etc/backup-verificado/config.json
sudo backup_verificado.py backup --config /etc/backup-verificado/config.json --so gitea,uptime-kuma
sudo backup_verificado.py verificar /srv/backups/servicos/backup_2026-12-21_033000.tar.zst
```

Run as root if the folders belong to other users (containers, for example).

### Configuration

| Field | Meaning |
|---|---|
| `destino` | backup folder (absolute path). Created as 700; if it exists, it must be 700 and owned by the same user. |
| `copia` | optional: second folder, ideally on another disk. |
| `dias` | days to keep (default 14). |
| `origens` | name → list of absolute paths (folder or file). `excluir` takes patterns (`cache`, `*.log`, `data/tmp`) relative to the folder. |

Example: [`exemplos/config.exemplo.json`](exemplos/config.exemplo.json). A hardened systemd `.service` and `.timer`
are in [`exemplos/`](exemplos/).

## Restoring for real

The archive is a plain `tar` with full paths:

```bash
tar --zstd -tf backup_2026-12-21_033000.tar.zst | less
mkdir /tmp/restore && sudo tar -C /tmp/restore --zstd -xpf backup_2026-12-21_033000.tar.zst
```

## Off-site copies

The archive is not encrypted: it is meant for local disks. For off-site copies, run an encrypting tool such as
[restic](https://restic.net/) on top of the `destino` folder.

## Tests

```bash
python3 -m unittest discover -s testes -v
```

## License

[MIT](LICENSE). Contributions welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).
