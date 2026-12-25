<!-- Status: atual. Última verificação: 2026-12-25 (APIs ao vivo não reconsultadas). Dono: regras duras, comportamento das fontes e índice da documentação. -->
# licitacoes-mcp agent contract

## Mission and canonical location

Servidor MCP somente-leitura para licitações públicas brasileiras (PNCP + Compras.gov.br).
Repositório público: `https://github.com/cYoren/licitacoes-mcp`.
Cópia canônica na VPS: `/root/projects/licitacoes-mcp`.

## Hard rules

1. **Somente leitura.** Nunca adicione `POST`, `PUT`, `PATCH` ou `DELETE` contra as fontes.
   O servidor descobre, detalha e compara preço. Não submete proposta, não autentica,
   não representa ninguém em disputa.
2. **Sem credencial.** As fontes são públicas. Não introduza chave de API, token ou login.
3. **Sem inventar endpoint.** Todo caminho vem das especificações OpenAPI oficiais
   (`https://pncp.gov.br/pncp-api/v3/api-docs`, `https://dadosabertos.compras.gov.br/v3/api-docs`)
   e é validado ao vivo antes de virar ferramenta.
4. **Proveniência visível.** Toda resposta aponta para o link oficial do PNCP.
   Nunca apresente dado derivado como se fosse o documento original.

## Verification before commit

```bash
pytest -m "not live"        # offline, obrigatório
pytest                      # inclui fumaça contra as APIs reais
python -c "from licitacoes_mcp.server import server; print(server.name)"
```

Um endpoint novo só entra depois de uma chamada real bem-sucedida registrada em `tests/test_live.py`.

## Known source behaviour

- Ambas as fontes exigem `tamanhoPagina >= 10`.
- O detalhe da contratação migrou de `/api/pncp/v1/...` para `/api/consulta/v1/...`.
- A URL pública de uma contratação é `https://pncp.gov.br/app/editais/{cnpj}/{ano}/{sequencial}`.
  O índice de busca devolve `item_url` como `/compras/...`, que responde 404. Nunca copie
  esse campo: reconstrua a URL a partir de `orgao_cnpj`, `ano` e `numero_sequencial`
  (use `sources.link_pncp`).
- O endpoint de consulta devolve a unidade em `unidadeOrgao`; `unidadeAdministrativa`
  vem nulo. Aceite os dois.
- A busca textual (`/api/search/`) devolve ~90 campos por documento; sempre normalize.
- A busca textual não é documentada no OpenAPI, mas é estável e é a que o próprio site usa.
- Rate limit real: chamadas sequenciais rápidas podem falhar. Respeite o retry/backoff do cliente.

## Publication

Repositório público. Antes de publicar: sem credencial, sem dado pessoal, sem URL interna da VPS,
`LICENSE` presente, `README` com uso verificável.

## Documentação

Este arquivo é o índice da documentação: são só três arquivos Markdown e
não há pasta `docs/`. Precedência para fatos, quando as fontes divergem:
código e as APIs oficiais primeiro, depois este contrato, depois o README,
depois o CONTRIBUTING. As Hard rules não entram nessa ordem: se o código as
contraria, o errado é o código. Documento sem cabeçalho de status, data ou
linha neste índice é não verificado: confira contra o código antes de citar.

| Arquivo | Status | É dono de |
| --- | --- | --- |
| `AGENTS.md` | atual | Regras duras, comportamento conhecido das fontes, índice e regras de escrita da documentação. |
| `README.md` | atual | Instalação, uso e resumo das ferramentas para quem chega. A lista de ferramentas é cópia: quem manda é `src/licitacoes_mcp/server.py`, e a tabela do README muda no mesmo PR que adiciona, remove ou renomeia ferramenta. |
| `CONTRIBUTING.md` | atual | Termos de licença das contribuições e sign-off. O texto da licença é o `LICENSE`; não copie termos dele para outro arquivo. |

Donos canônicos, um por fato. Os outros arquivos apontam, não copiam:

- Ferramentas e descrições: `src/licitacoes_mcp/server.py`. Descrição de
  ferramenta é texto carregado pelo cliente MCP, não é documentação: sem
  cabeçalho de status dentro dela.
- Caminhos e comportamento das fontes: código em
  `src/licitacoes_mcp/sources.py` e `client.py`, com o resumo na
  seção Known source behaviour acima. Se o comportamento mudar, os dois
  mudam no mesmo PR; o README não repete esse resumo além do mínimo para
  uso.
- Versão, dependências e configuração do pytest: `pyproject.toml`. Documento
  não copia número de versão. Comandos de teste: seção Verification before
  commit acima.
- Licença: `LICENSE`. Nome e listagens: seção Licença e nome do README.

Regras de escrita:

- Documento novo entra, no mesmo PR, com linha neste índice e cabeçalho de
  status (atual, substituído, arquivado ou histórico, com data da última
  verificação, dono e, se houver, o que ele substitui ou quando expira).
  Com três arquivos, documento novo quase sempre é sinal de que o dono
  canônico devia crescer: estenda o dono ou aponte para ele antes de criar
  arquivo.
- Auditoria, plano, handoff e relatório de status nascem históricos: data
  no cabeçalho, nunca linkados dos pontos de entrada como atuais. Se um
  dia houver material assim, crie `docs/archive/` com banner em cada
  arquivo e mova este índice para `docs/README.md` no mesmo PR.
- Corrija ou sinalize documento errado no PR que descobriu o erro.
- Saída gerada é carimbada com o gerador e nunca editada à mão.
- Só nomes de credencial em documento, nunca valores. Este repositório não
  usa credencial nenhuma: se um documento pedir uma, ele está errado.
