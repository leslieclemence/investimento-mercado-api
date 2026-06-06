# Investimentos Mercado API

API REST para dados do mercado financeiro brasileiro, rodando como **AWS Lambda** (Python 3.13 / arm64) com **FastAPI** + **Mangum**. Fornece cotações em tempo real, indicadores econômicos, PTAX e informações do Tesouro Direto.

---

## Sumário

- [Visão geral](#visão-geral)
- [Stack](#stack)
- [Endpoints](#endpoints)
- [Autenticação](#autenticação)
- [Variáveis de ambiente](#variáveis-de-ambiente)
- [Desenvolvimento local](#desenvolvimento-local)
- [Testes](#testes)
- [Deploy](#deploy)
- [Estrutura do projeto](#estrutura-do-projeto)

---

## Visão geral

```
Base path: /investimento-mercado-api
```

O cache aquece de forma preguiçosa (lazy) na primeira requisição de cada serviço. Não há pré-carga no cold start, o que mantém o tempo de inicialização da Lambda reduzido.

---

## Stack

| Componente | Tecnologia |
|---|---|
| Framework web | FastAPI |
| Adapter Lambda | Mangum |
| Autenticação | AWS Cognito (JWT / JWKS) |
| Cotações RV | yfinance (Yahoo Finance) |
| Dados econômicos | Banco Central do Brasil (API pública) |
| Tesouro Direto | Tesouro Transparência (API pública) |
| Armazenamento de cache | Amazon S3 |
| Infraestrutura | AWS SAM (CloudFormation) |
| Linguagem | Python 3.13 |
| Arquitetura Lambda | arm64 |

---

## Endpoints

Todos os endpoints (exceto `/health`) exigem autenticação via Bearer token.

### Saúde

| Método | Caminho | Descrição |
|---|---|---|
| `GET` | `/health` | Verificação de saúde da API |

### Cotações — Renda Variável

| Método | Caminho | Parâmetros | Descrição |
|---|---|---|---|
| `GET` | `/cotacao/{ticker}` | `force` (bool, opcional) | Cotação em tempo real de um ativo |
| `GET` | `/cotacao` | `tickers` (string, obrigatório), `force` (bool) | Cotações em lote — até 20 tickers separados por vírgula |

**Exemplo:**
```
GET /investimento-mercado-api/cotacao/PETR4
GET /investimento-mercado-api/cotacao?tickers=PETR4,VALE3,AAPL
```

### Indicadores Econômicos

| Método | Caminho | Parâmetros | Descrição |
|---|---|---|---|
| `GET` | `/indicadores` | `ano` (int, opcional) | Todos os indicadores do ano (CDI, IPCA, IGP-M, IPCA-15) |
| `GET` | `/indicadores/taxas-atuais` | — | Taxas anualizadas/acumuladas atuais |

### PTAX (Dólar)

| Método | Caminho | Parâmetros | Descrição |
|---|---|---|---|
| `GET` | `/ptax` | `ano_mes` (YYYY-MM, obrigatório) | Cotação PTAX USD/BRL de fechamento para a competência |

**Exemplo:**
```
GET /investimento-mercado-api/ptax?ano_mes=2025-12
```

### Tesouro Direto

| Método | Caminho | Parâmetros | Descrição |
|---|---|---|---|
| `GET` | `/tesouro/titulos` | — | Lista todos os títulos ativos do Tesouro Direto |
| `GET` | `/tesouro/panorama` | `nome` (string), `periodo` (1m/3m/6m/1y/2y/5y/max) | Histórico de preços e taxas de um título |

**Exemplo:**
```
GET /investimento-mercado-api/tesouro/panorama?nome=Tesouro+IPCA%2B+2035&periodo=1y
```

---

## Autenticação

A API utiliza **AWS Cognito** para autenticação via JWT. Toda requisição (exceto `/health`) deve incluir o cabeçalho:

```
Authorization: Bearer <id_token>
```

O token é validado contra o JWKS do pool Cognito configurado. Um arquivo `jwks.json` pode ser empacotado junto ao código para reduzir latência no cold start.

---

## Variáveis de ambiente

| Variável | Padrão | Descrição |
|---|---|---|
| `COGNITO_ISSUER` | `https://cognito-idp.sa-east-1.amazonaws.com/sa-east-1_Wu2BcAcg8` | Issuer do pool Cognito |
| `COGNITO_AUDIENCE` | `6cntsvt6296d4jpl6qerc1911q` | Client ID do Cognito |
| `ALLOWED_CLIENT_IDS` | `["6cntsvt6296d4jpl6qerc1911q"]` | Client IDs permitidos |
| `S3_BUCKET` | `investimentos-249848547777` | Bucket S3 para cache |
| `S3_REGION` | `sa-east-1` | Região do bucket S3 |
| `S3_PROFILE` | `None` | Perfil AWS (somente local) |
| `INVESTIMENTOS_MERCADO_JWKS_FILE` | `jwks.json` (junto ao handler) | Caminho para o arquivo JWKS local |

---

## Desenvolvimento local

### Pré-requisitos

- Python 3.13+
- AWS CLI configurado (perfil `pessoal`)
- [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html)

### Configuração

```bash
# Clone o repositório
git clone <url-do-repo>
cd pessoal_investimentos_mercado_api

# Crie e ative o ambiente virtual
python -m venv .venv
source .venv/bin/activate  # macOS/Linux

# Instale as dependências
pip install -r app/requirements.txt
```

### Executar localmente com SAM

```bash
cd app
sam build
sam local start-api --port 3000
```

### Executar diretamente com Uvicorn (sem Lambda)

```bash
cd app
uvicorn investimentos_mercado.app:app --reload --port 8000
```

---

## Testes

```bash
# A partir da raiz do projeto
pytest app/tests/ -v
```

Os testes usam mocks para I/O de rede (Yahoo Finance, Banco Central, Tesouro), garantindo execução rápida e sem dependências externas.

---

## Deploy

### Via script de deploy customizado

```bash
python camedics_lambda_deployer/lambda_deployer.py --target app
```

### Via AWS SAM

```bash
cd app
sam build
sam deploy  # usa configurações do samconfig.toml
```

As configurações de deploy estão em [app/samconfig.toml](app/samconfig.toml):

- **Stack**: `investimento-mercado-api-stack`
- **Região**: `sa-east-1`
- **Perfil AWS**: `pessoal`

---

## Estrutura do projeto

```
├── app/
│   ├── app.py                  # Instância FastAPI e registro de rotas
│   ├── auth.py                 # Validação JWT Cognito / JWKS
│   ├── config.py               # Settings via pydantic-settings
│   ├── dependencies.py         # Dependências FastAPI (autenticação)
│   ├── handler.py              # Entrypoint Mangum para Lambda
│   ├── jwks.json               # JWKS empacotado para cache local
│   ├── middlewares.py          # GZip, limite de body, security headers
│   ├── requirements.txt        # Dependências Python
│   ├── template.yaml           # SAM / CloudFormation template
│   ├── samconfig.toml          # Configurações do SAM CLI
│   ├── investimentos_mercado/  # Pacote principal (package root)
│   ├── rotas/
│   │   ├── cotacao.py          # Endpoints de cotações RV
│   │   ├── indicadores.py      # Endpoints de indicadores econômicos
│   │   ├── ptax.py             # Endpoint de PTAX
│   │   └── tesouro.py          # Endpoints do Tesouro Direto
│   ├── services/
│   │   ├── cdi.py              # Serviço CDI (Banco Central)
│   │   ├── cotacao.py          # Serviço Yahoo Finance
│   │   ├── indicadores.py      # Orquestração de indicadores
│   │   ├── normalizacao.py     # Normalização de dados
│   │   ├── s3_store.py         # Cache no S3
│   │   └── tesouro.py          # Serviço Tesouro Direto
│   └── tests/
│       ├── conftest.py
│       ├── helpers.py
│       ├── test_handler.py
│       └── test_rotas.py
└── camedics_lambda_deployer/
    ├── lambda_deployer.py      # Script de deploy customizado
    └── README.md
```
