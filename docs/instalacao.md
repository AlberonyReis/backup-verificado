# Manual de instalação

Este guia instala o backup-verificado num servidor Linux (Debian, Ubuntu e derivados) e deixa o backup rodando
todo dia sozinho. Leva uns 15 minutos. Cada passo diz o que o comando faz.

Você vai precisar de acesso de administrador (`sudo`). Os exemplos usam:

| O quê | Caminho do exemplo | Troque por |
|---|---|---|
| Programa | `/usr/local/bin/backup_verificado.py` | (pode manter) |
| Configuração | `/etc/backup-verificado/config.json` | (pode manter) |
| Backups | `/srv/backups/servicos` | uma pasta com espaço livre |
| Segunda cópia | `/mnt/outro-disco/backups-servicos` | uma pasta **noutro disco** (opcional) |

## 1. Conferir os requisitos

```bash
python3 --version          # precisa ser 3.11 ou mais novo
tar --version | head -1    # GNU tar
zstd --version             # compressão; se faltar: sudo apt install zstd
```

Se o Python for mais velho que 3.11 (Ubuntu 22.04 vem com 3.10), instale um mais novo antes ou use o Ubuntu 24.04.

## 2. Baixar e instalar o programa

```bash
cd /tmp
curl -fsSLO https://raw.githubusercontent.com/AlberonyReis/backup-verificado/v1.0.1/backup_verificado.py
python3 backup_verificado.py --version       # deve mostrar 1.0.1
sudo install -o root -g root -m 755 backup_verificado.py /usr/local/bin/
```

O `install` copia o arquivo para `/usr/local/bin` com dono root e permissão de execução. O endereço aponta para uma
versão fixa (`v1.0.1`): assim você sabe exatamente o que instalou. Versões novas ficam em
[Releases](https://github.com/AlberonyReis/backup-verificado/releases).

## 3. Escolher o que entra no backup

Antes de escrever a configuração, descubra onde cada serviço guarda os dados. Em serviços com Docker:

```bash
sudo docker ps --format '{{.Names}}'                                # nomes dos contêineres
sudo docker inspect -f '{{range .Mounts}}{{.Source}}  {{end}}' NOME # pastas montadas de um contêiner
```

Regras práticas:
- Entra: bancos de dados SQLite, configurações, chaves e arquivos enviados pelos usuários.
- Fica de fora (`excluir`): cache, logs, miniaturas e qualquer coisa que o serviço baixa ou recria sozinho.
- Bancos **PostgreSQL ou MySQL** não podem ser copiados como arquivos com o serviço rodando. Faça antes um dump
  (`pg_dump`, `mysqldump`) para uma pasta e ponha essa pasta no backup.

## 4. Escrever a configuração

```bash
sudo install -d -o root -g root -m 700 /etc/backup-verificado
sudo nano /etc/backup-verificado/config.json
```

Exemplo (ajuste os caminhos):

```json
{
  "destino": "/srv/backups/servicos",
  "copia": "/mnt/outro-disco/backups-servicos",
  "dias": 14,
  "origens": {
    "uptime-kuma": [{"caminho": "/srv/apps/uptime-kuma"}],
    "gitea": [{"caminho": "/srv/apps/gitea", "excluir": ["data/queues", "data/indexers", "data/log"]}],
    "configs": ["/etc/fstab", "/etc/ssh/sshd_config"]
  }
}
```

- `destino`: onde ficam os backups. O programa cria a pasta com permissão 700. Se ela já existir, precisa ser
  700 e do root.
- `copia`: opcional. Uma segunda pasta, de preferência noutro disco. Sem ela, apague a linha.
- `dias`: quantos dias de backup manter.
- `origens`: um nome para cada serviço e a lista de pastas ou arquivos dele. Os padrões em `excluir` são relativos
  à pasta (`cache`, `*.log`, `data/tmp`).

Confira se o JSON está válido:

```bash
sudo python3 -m json.tool /etc/backup-verificado/config.json > /dev/null && echo "JSON ok"
```

## 5. Rodar a primeira vez

```bash
sudo backup_verificado.py backup --config /etc/backup-verificado/config.json
```

Uma rodada boa termina assim:

```text
[backup-verificado] uptime-kuma: /srv/apps/uptime-kuma: 12 arquivo, 1 sqlite
[backup-verificado] gitea: /srv/apps/gitea: 840 arquivo, 1 link, 3 fora
[backup-verificado] configs: /etc/fstab: 1 arquivo
[backup-verificado] configs: /etc/ssh/sshd_config: 1 arquivo
[backup-verificado] restauração de teste ok: 855 itens, 1 bancos; /srv/backups/servicos/backup_2026-12-22_033000.tar.zst (14.2 MB)
[backup-verificado] segunda cópia ok: /mnt/outro-disco/backups-servicos/backup_2026-12-22_033000.tar.zst
```

"fora" é o que foi excluído de propósito. A linha que importa é **restauração de teste ok**: o backup foi aberto
numa pasta temporária e conferido arquivo por arquivo. Se algo der errado, veja [Problemas comuns](#problemas-comuns).

Para testar uma origem só: `--so gitea` (vários: `--so gitea,uptime-kuma`).

## 6. Agendar para todo dia

O backup roda pelo systemd (o agendador do Linux), às 3h30.

```bash
cd /tmp
curl -fsSLO https://raw.githubusercontent.com/AlberonyReis/backup-verificado/v1.0.1/exemplos/backup-verificado.service
curl -fsSLO https://raw.githubusercontent.com/AlberonyReis/backup-verificado/v1.0.1/exemplos/backup-verificado.timer
nano backup-verificado.service
```

No `.service`, ajuste a linha `ReadWritePaths=` para as suas pastas de `destino` e `copia`. Ela é uma proteção:
durante o backup, o resto do sistema fica só para leitura. Se o destino estiver noutro disco, descomente a linha
`RequiresMountsFor=`: assim o backup não roda com o disco desmontado.

```bash
sudo install -m 644 backup-verificado.service backup-verificado.timer /etc/systemd/system/
sudo systemctl daemon-reload                         # o systemd lê os arquivos novos
sudo systemctl start backup-verificado.service       # roda agora, para testar
journalctl -u backup-verificado -n 20 --no-pager     # deve terminar em "restauração de teste ok"
sudo systemctl enable --now backup-verificado.timer  # liga o agendamento
systemctl list-timers backup-verificado.timer        # mostra a próxima rodada
```

O horário fica na linha `OnCalendar=` do `.timer`. `Persistent=true` faz o backup rodar ao ligar o servidor se ele
estava desligado na hora marcada.

## 7. Acompanhar

```bash
systemctl status backup-verificado.service       # resultado da última rodada
journalctl -u backup-verificado --since today    # log de hoje
ls -lh /srv/backups/servicos                     # backups guardados
```

Para ser avisado quando falhar, ligue um alerta no próprio systemd (`OnFailure=` com um serviço que mande e-mail
ou mensagem) ou use um monitor de "estou vivo", como o healthchecks.io, chamado depois do backup.

De vez em quando, teste de novo um backup antigo:

```bash
sudo backup_verificado.py verificar /srv/backups/servicos/backup_2026-12-22_033000.tar.zst
```

## 8. Restaurar

O backup é um `tar` comum com os caminhos completos.

```bash
B=/srv/backups/servicos/backup_2026-12-22_033000.tar.zst
tar --zstd -tf "$B" | less                                 # ver o que tem dentro
sudo mkdir /tmp/restaura
sudo tar -C /tmp/restaura --zstd -xpf "$B"                 # extrair tudo, com donos e permissões
```

Os arquivos ficam em `/tmp/restaura/<caminho original>`, por exemplo `/tmp/restaura/srv/apps/uptime-kuma`.
Para voltar um serviço:

1. Pare o serviço (`sudo docker stop NOME` ou `sudo systemctl stop NOME`).
2. Guarde a pasta atual com outro nome, por segurança: `sudo mv /srv/apps/uptime-kuma /srv/apps/uptime-kuma.antes`.
3. Copie a restaurada: `sudo cp -a /tmp/restaura/srv/apps/uptime-kuma /srv/apps/`.
4. Ligue o serviço e confira se ele abriu com os dados.
5. Só depois de conferir, apague a pasta `.antes`.

Para extrair só um serviço: `sudo tar -C /tmp/restaura --zstd -xpf "$B" ./srv/apps/uptime-kuma` (o caminho começa com `./`, como aparece na lista do `tar -tf`).

## 9. Atualizar

Baixe a versão nova (passo 2, trocando `v1.0.1` pela nova) e rode uma vez à mão (passo 5). A configuração e os
backups antigos continuam valendo.

## 10. Desinstalar

```bash
sudo systemctl disable --now backup-verificado.timer
sudo rm /etc/systemd/system/backup-verificado.service /etc/systemd/system/backup-verificado.timer
sudo systemctl daemon-reload
sudo rm /usr/local/bin/backup_verificado.py
```

A configuração (`/etc/backup-verificado`) e os backups ficam onde estão: apague só se tiver certeza.

## Para mandar à nuvem

O backup não é cifrado. Para uma cópia fora de casa, use uma ferramenta que cifre, como o
[restic](https://restic.net/), apontando para a pasta `destino`, num horário depois do backup (por exemplo, 4h15).

## Problemas comuns

| Mensagem | O que fazer |
|---|---|
| `precisa ser pasta 700 do usuário que roda o backup` | A pasta de destino existe com outra permissão ou outro dono. `sudo chown root:root PASTA && sudo chmod 700 PASTA`. |
| `'destino' precisa ser um caminho absoluto` (ou outro erro de configuração) | Use caminhos começando com `/`. Confira o JSON com `python3 -m json.tool`. |
| `FileNotFoundError` numa origem e `incompleto: NOME` no fim | O caminho daquela origem não existe. As outras foram guardadas; os backups antigos não foram apagados. Corrija o caminho. |
| `nenhuma origem foi copiada` | Nenhum caminho da configuração existe, ou todos estão vazios. Nada foi guardado. |
| `PermissionError` | Rode com `sudo`. |
| `BlockingIOError` | Outro backup ainda está rodando (por exemplo, o do timer). Espere terminar. |
| `zstd: Cannot exec` ou erro do `tar` | Falta o zstd: `sudo apt install zstd`. |
| `integrity_check da cópia falhou` | O banco de origem pode estar com defeito. Rode `sqlite3 ARQUIVO "pragma integrity_check"` nele e veja a documentação do serviço. |
| `restauração diferente` ou `bancos com defeito na restauração` | O arquivo gerado não confere. Pode ser disco cheio ou com defeito: veja `df -h` e `dmesg`. O backup não foi guardado. |
| O serviço do systemd falha, mas à mão funciona | Quase sempre é o `ReadWritePaths=`: ele precisa listar o `destino` e a `copia`. |
