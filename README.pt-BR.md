# Mostra em Descoberta

[English](README.md)

Plataforma para transformar mostras científicas em um jogo. Cada visitante recebe um **passaporte**
anônimo em forma de cartão. Ele visita os estandes, lê o QR de cada projeto e avalia o projeto nos
critérios dele. Cada avaliação rende assinaturas e selos. A organização acompanha em tempo real a
entrega de passaportes, as chamadas de ônibus, os sorteios, os avisos e os resultados; cada equipe vê o
retorno do próprio projeto.

<p>
  <img src="docs/screenshots/visitor-progress.png" alt="Progresso, selos e projetos avaliados" width="260">
  <img src="docs/screenshots/visitor-stand.png" alt="Formulário de avaliação" width="260">
</p>
<img src="docs/screenshots/admin-indicators.png" alt="Indicadores da organização" width="800">

## Funcionalidades

- **Visitante:**
  - sem cadastro e sem dados pessoais;
  - ativação pelo QR do cartão ou digitando o código;
  - leitor de QR com alternativa manual;
  - progresso, desafio principal e 9 selos;
  - mapa dos projetos, avisos e prêmios ganhos.
- **Avaliação:**
  - uma por passaporte e projeto, nota de 1 a 5 por critério;
  - reenvio seguro;
  - critérios versionados e com peso;
  - avaliação da banca separada.
- **Organização:**
  - vários eventos, cada um com ciclo de vida: rascunho, aberto, encerrado, arquivado;
  - usuários com papéis: organização, atendimento, banca, equipe;
  - emissão em lote e impressão de cartões;
  - balcão de entrega sem cartão duplicado entre atendentes;
  - revogação;
  - escolas e turmas, e chamada de ônibus que pausa os visitantes envolvidos;
  - projetos, cursos e cartazes com QR;
  - ranking com elegibilidade configurável e divulgação;
  - sorteios, avisos, indicadores;
  - exportação CSV, XLSX e PDF;
  - trilha de auditoria.
- **Equipes:** link privado com os resultados do próprio projeto e exportação.
- **Tempo real** via Server-Sent Events e PWA instalável.
- **Migração** do sistema original, com reconciliação (veja [docs/legacy.md](docs/legacy.md)).

## Arquitetura

```mermaid
flowchart LR
  B["Celulares e computadores<br/>SPA React + service worker"] -->|HTTPS| P[Proxy reverso]
  P --> A["FastAPI<br/>API + SSE + SPA estática"]
  A --> D[(PostgreSQL 16)]
```

**Tecnologias.**
- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic 2, PostgreSQL 16.
- **Frontend:** React 19, TypeScript, Vite, Tailwind CSS 4.
- **Testes:** pytest, Vitest, Playwright.
- **Implantação:** Docker Compose; Caddy é opcional, para HTTPS automático.

Nenhum serviço pago ou CDN é necessário. Veja [docs/architecture.md](docs/architecture.md).

## Início rápido (Docker Compose)

Pré-requisito: Docker Engine com o plugin Compose.

```bash
git clone https://github.com/itsuki-ALMA/mostra-descoberta.git
cd mostra-descoberta
cp .env.example .env                 # edite: POSTGRES_PASSWORD, MD_PUBLIC_BASE_URL, MD_ALLOWED_HOSTS
docker compose build
docker compose up -d db
docker compose run --rm app alembic upgrade head
docker compose run --rm app python -m app.cli create-admin --email voce@example.org --name "Seu Nome"
docker compose up -d app
```

| Endereço | Uso |
|---|---|
| `http://127.0.0.1:8000/admin` | organização: entrar, criar o evento, emitir passaportes, cadastrar projetos, imprimir cartazes |
| `http://127.0.0.1:8000/` | visitantes (normalmente aberto pelo QR do cartão) |

- **Celulares e câmera.** O leitor de QR pela câmera exige HTTPS. Defina `MD_DOMAIN` e rode
  `docker compose --profile https up -d` para ter certificados automáticos, ou siga o teste em rede
  local em [docs/operations.md](docs/operations.md).
- **Parar.** `docker compose down`. Os dados ficam no volume `db-data`.
- **Backup.** `deploy/backup.sh`. Para restaurar: `deploy/restore.sh <arquivo> --yes`.

A imagem de produção se recusa a iniciar com configurações inseguras; veja
[docs/security.md](docs/security.md).

## Desenvolvimento

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e "backend[dev]"
cd frontend && npm ci
```

O [docs/development.md](docs/development.md) cobre:
- o banco local;
- os dados de demonstração (`python -m app.cli seed-demo completo`);
- os servidores de desenvolvimento;
- todas as verificações.

| Suíte | Resultado na v1.0 |
|---|---|
| Backend (pytest, PostgreSQL) | 116 testes, 93% de cobertura de linhas e ramos |
| Caracterização do sistema original | 43 testes |
| Unitários do frontend (Vitest) | 8 testes |
| Ponta a ponta (Playwright, celular, tablet e desktop) | 15 (5 fluxos × 3 tamanhos de tela) |

## Desempenho

Medido em uma única máquina (8 núcleos, 4 workers, PostgreSQL no mesmo host); detalhes em
[docs/performance.md](docs/performance.md).

| Cenário | Resultado |
|---|---|
| 1.000 visitantes com 20–60 s entre ações, chegadas ao longo de 2 min | leituras p95 51 ms, escritas p95 120 ms, 0 erros |
| Idem, os 1.000 ativando no mesmo segundo | 0 erros, mas ativação p95 de cerca de 14 s enquanto a fila escoa |
| 10.000 visitantes, 300 projetos, 100.000 avaliações, 50 clientes | 216 req/s, leituras p95 528 ms, escritas p95 710 ms, 0 erros |
| Idem, 200 clientes | 197 req/s (CPU saturada), p95 de cerca de 4 s, 0 erros |

Nenhuma avaliação foi perdida ou duplicada em nenhuma execução.

## Segurança e privacidade

- O visitante é identificado só pelo código anônimo do cartão. O sistema não guarda nome, e-mail ou
  telefone de visitantes, e os logs não registram IP.
- O nome da equipe é público: evite nomes completos de estudantes, muitos deles menores de idade.
- As sessões usam cookies HttpOnly com proteção CSRF. As senhas da organização usam Argon2. Tentativas
  de login, de código de cartão e de código de equipe têm limite.
- Toda consulta é restrita ao evento, e as permissões são verificadas no servidor.

Detalhes e como relatar vulnerabilidades: [docs/security.md](docs/security.md) e [SECURITY.md](SECURITY.md).


## Documentação

A documentação técnica em `docs/` está em inglês:
- [Regras de negócio](docs/business-rules.md)
- [API](docs/api.md)
- [Arquitetura](docs/architecture.md)
- [Operação, backup e solução de problemas](docs/operations.md)
- [Segurança e privacidade](docs/security.md)
- [Desempenho](docs/performance.md)
- [Sistema original e migração](docs/legacy.md)
- [Roadmap](docs/roadmap.md)

## Limitações

- **Conexão.** A avaliação precisa de conexão. Nada fica guardado offline para envio depois.
- **Capacidade** de cerca de 200 req/s com 4 workers na máquina de teste. Centenas de visitantes lendo o cartão no mesmo segundo esperam alguns segundos; veja [docs/performance.md](docs/performance.md).
- **QR dos estandes** é impresso em local público: identifica o projeto, mas não prova presença.

## Autor

Alex Constantino ([itsuki-ALMA](https://github.com/itsuki-ALMA))

## Licença

[MIT](LICENSE) © 2026 Alex Constantino. Componentes de terceiros mantêm as próprias licenças: veja
[THIRD_PARTY.md](THIRD_PARTY.md).
