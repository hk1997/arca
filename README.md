# Arca

**Arca** is a mobile-first personal superapp for daily automations — starting with multi-currency wealth tracking, household spending, portfolio analytics, and financial goals, built to cleanly plug in new daily workflows over time.

## Architecture (Serverless AWS)

- **Frontend:** React + TypeScript + Vite (Mobile-first PWA) hosted on **S3 + CloudFront**
- **Backend:** Python 3.12 (**FastAPI + Mangum**) on **AWS Lambda + API Gateway HTTP API**
- **Database & Cache:** **Amazon DynamoDB** (On-Demand, single-table design + TTL cache)
- **Auth:** **Amazon Cognito**
- **Automations / Crons:** **Amazon EventBridge Scheduler** → Python Lambdas
- **Infrastructure as Code:** **AWS CDK (Python)**
- **CI/CD:** **GitHub Actions** (AWS OIDC)

## Planned Core Modules

1. **Auth & Household** — Solo or linked partner/household mode
2. **Wealth & Accounts** — Multi-currency accounts (GBP, USD, INR, EUR), ledger transfers, nightly net worth snapshots
3. **Spend** — Monthly expense tracking, joint splits, bank CSV import, regex auto-categorization
4. **Invest** — Multi-broker portfolio tracking, CSV imports, live pricing, realized P&L & benchmarks
5. **Hub & Automations** — Financial goals, scheduled daily/monthly automations, and future plugin modules (e.g., AI Stock Research)
