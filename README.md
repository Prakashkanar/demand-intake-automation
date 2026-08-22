# Demand Intake & Team Formation

Phase 1 Streamlit MVP: capture a demand, rank employees, confirm availability, create a Jira issue, and update allocation — with status tracking from day one.

Matching, availability, and Jira live in `src/` so Phase 2 can automate one stage at a time without rewriting the UI.

## Run

```powershell
cd $HOME\demand-intake-automation
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
streamlit run app.py
```

Without Jira credentials the app runs in **demo mode**: it still writes a ticket log and updates employee availability, but does not call Jira.

## Connect Jira

1. Create an [Atlassian API token](https://id.atlassian.com/manage-profile/security/api-tokens).
2. Set values in `.env`:

```
JIRA_SERVER=https://your-domain.atlassian.net
JIRA_EMAIL=you@company.com
JIRA_API_TOKEN=your-token
JIRA_PROJECT_KEY=DEM
JIRA_ISSUE_TYPE=Task
```

The assignee is the first confirmed employee (`jira_account_id` if present, otherwise email in `contact`). Assignment is best-effort if the Jira user cannot be resolved.

## Layout

| Path | Role |
| --- | --- |
| `app.py` | Coordinator UI only |
| `src/schema.py` | Demand record + status enum (`draft` → `jira_created`) |
| `src/matching.py` | Ranked shortlist (role, skills, allocation) |
| `src/availability.py` | Allocation bump after assignment |
| `src/jira_client.py` | Create + assign issue |
| `src/pipeline.py` | Manual-trigger flow used by Streamlit |
| `data/employees.csv` | Employee/skills table (Snowflake-shaped) |

## Statuses

`draft` → `matched` → `confirmed` → `team_formed` → `jira_created` (`classified` is reserved for Phase 2).

Duplicate Jira create is blocked when `jira_key` is already set.

## Phase 2 reuse

Keep the same demand and employee shapes. Replace CSV loaders with Snowflake, swap the intake form for SharePoint, and call `rank_candidates` / `create_and_assign_issue` from FastAPI instead of Streamlit.
