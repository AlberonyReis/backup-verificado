# Política de segurança

🇺🇸 English below.

## Versões com correção de segurança

| Versão | Recebe correção |
|---|---|
| 1.x (a mais recente) | ✅ |
| anteriores | ❌ |

## Como relatar uma vulnerabilidade

**Não abra uma issue pública.** Use o relato privado do GitHub:
aba **Security** → **Report a vulnerability**
([link direto](https://github.com/AlberonyReis/backup-verificado/security/advisories/new)).
Só o mantenedor vê o relato.

Ajuda informar: o que acontece, como reproduzir, a versão e o impacto.
**Não mande chaves ou senhas reais**: use valores de exemplo.

Prazos (projeto mantido por uma pessoa, em tempo livre):
- resposta inicial em até **7 dias**;
- correção ou plano em até **30 dias** para problemas confirmados.

Depois da correção, publico uma versão nova e, se você quiser, dou o crédito pelo relato.

## O que é considerado vulnerabilidade aqui

- um backup que passa na verificação mas não restaura os dados de verdade;
- arquivos do backup gravados com permissão aberta (legíveis por outros usuários);
- um jeito de um usuário comum, controlando o conteúdo de uma origem (links simbólicos, nomes de arquivo), fazer o
  backup rodando como root ler ou gravar fora das pastas configuradas;
- falhas nas proteções do `backup-verificado.service` de exemplo.

## O que não é

- quem já tem acesso de root ao servidor;
- o backup não ser cifrado: ele foi feito para ficar em disco local; para mandar à nuvem, use uma ferramenta que
  cifre (por exemplo, restic) por cima dele (ver README).

---

# Security policy (English)

- **Supported:** latest 1.x release.
- **Report privately**, never in a public issue: **Security** tab → **Report a vulnerability**
  ([direct link](https://github.com/AlberonyReis/backup-verificado/security/advisories/new)). Don't include real data or passwords.
- Initial reply within 7 days; fix or plan within 30 days for confirmed issues.
- **In scope:** a backup that passes verification but doesn't really restore; backup files with open permissions;
  a regular user who controls a source (symlinks, file names) making a root backup read or write outside the configured
  paths; weaknesses in the example systemd hardening.
- **Out of scope:** attackers who already have root; the archive not being encrypted (by design: use restic or similar
  on top of it for off-site copies).
