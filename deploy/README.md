# Daily collecting

Every day at 04:23 UTC, the workflow [`collect.yml`](../.github/workflows/collect.yml) reads all
job sources and keeps the ads in a private container on Azure. Nothing depends on your computer.
Each step of the workflow is a step of [`daily.py`](daily.py).

**In short**

- **Set up once:** [a container, an identity and four settings on GitHub](#set-up), about
  15 minutes. Until then the workflow skips itself.
- **Cost:** less than 1 cent a month at first, about 5 cents a month after a year.
- **Nothing collected is public.** This repository is public, and so are its logs. They show
  counts per source only.
- **If a source fails,** the run fails and GitHub emails you. What the other sources returned is
  stored first.
- **Watch out:** GitHub [switches the schedule off](#github-switches-the-schedule-off) after
  60 days without activity in the repository.

## What a run does

1. **Collect:** read every source into a new run folder. This takes about 7 minutes and needs no
   access to Azure.
2. **Pull:** copy the database from the container, and any run the database does not hold yet.
3. **Load:** load the new run into the database.
4. **Push:** add the new run to the container, then replace the database.
5. **Check:** show the ads per source on the run's summary page. The run fails if a source that is
   switched on returned an error, no ads, or no ad that could be read.

The container looks like the local `data/` folder:

```text
raw/<run_id>/<source>.jsonl, run.json   what the sources returned; only ever added
llm_cache/<model>.jsonl                 the AI's answers; lines are only ever added
jobs.duckdb                             the database; can always be made again from the two above
```

An interrupted run does no harm. A run counts only once its `run.json` is there, and that file is
uploaded last. The next run loads every finished run the database lacks. If the database is
missing, damaged or of an older version, it is made again from all runs.

## What it costs

Azure's list prices for Germany West Central in USD, read from
[Azure's price list](https://learn.microsoft.com/rest/api/cost-management/retail-prices/azure-retail-prices)
on 2026-12-22:

| What | Amount | Price | Per month |
| --- | --- | --- | --- |
| Raw files | 6 MB a day, so 2.2 GB after a year | $0.0196 per GB a month (Hot, LRS) | $0.04 after a year |
| Database and AI answers | 3 MB on the first day, under 0.1 GB after a year | the same | under $0.01 |
| Reads and writes | about 25 a day | at most $0.054 per 10,000 | under $0.01 |
| Copying the database to GitHub | under 3 GB a month | first 100 GB a month are free | $0 |
| Identity, GitHub Actions (public repository) | | | $0 |

The 6 MB and 3 MB are measured on the ads of 2026-12-22. The growth of the database is an estimate.
The free 100 GB are shared with everything else in the subscription.

## Set up

Do this once the workflow is on `main`: GitHub runs a schedule only from there, and the identity
trusts only runs on `main`. Renaming the repository later stops the daily run until you
[update the identity](#when-a-run-fails).

### 1. The container and the identity

Open [Azure Cloud Shell](https://shell.azure.com) and choose Bash. First find the storage account:

```bash
RG=zugzwang
REPO=HojjatKamyabi/three-skills-away
az storage account list --resource-group $RG --query "[].name" --output tsv
```

If it lists the account of Zugzwang's delay history (`zugzwanghistory` and a number), use that one:

```bash
ACCOUNT=zugzwanghistory12345   # the name from the list
```

If the list is empty, create an account:

```bash
ACCOUNT=jobmarket$RANDOM$RANDOM   # 3 to 24 lowercase letters and digits, unique in Azure
az storage account create --name $ACCOUNT --resource-group $RG --location germanywestcentral \
  --sku Standard_LRS --kind StorageV2 --access-tier Hot --min-tls-version TLS1_2 \
  --allow-blob-public-access false --allow-shared-key-access false
```

Then create the private container:

```bash
az storage container-rm create --name jobs --storage-account $ACCOUNT --resource-group $RG \
  --public-access off
SCOPE="$(az storage account show --name $ACCOUNT --resource-group $RG --query id --output tsv)/blobServices/default/containers/jobs"
```

Next, the text by which the identity recognises runs of this repository on `main`. It contains
[two numbers](https://docs.github.com/actions/reference/security/oidc#immutable-subject-claims),
which GitHub's public API knows:

```bash
SUBJECT=$(curl -s https://api.github.com/repos/$REPO |
  jq -r '"repo:\(.owner.login)@\(.owner.id)/\(.name)@\(.id):ref:refs/heads/main"')
echo $SUBJECT   # must look like repo:<owner>@<number>/<repository>@<number>:ref:refs/heads/main
```

If it does, create the identity. It may use this container and nothing else:

```bash
az identity create --name jobmarket-collect --resource-group $RG
az identity federated-credential create --name github-main --identity-name jobmarket-collect \
  --resource-group $RG --issuer https://token.actions.githubusercontent.com \
  --subject "$SUBJECT" --audiences api://AzureADTokenExchange
PRINCIPAL=$(az identity show --name jobmarket-collect --resource-group $RG --query principalId --output tsv)
az role assignment create --role "Storage Blob Data Contributor" --scope "$SCOPE" \
  --assignee-object-id $PRINCIPAL --assignee-principal-type ServicePrincipal

# You need the same role to look into the container and to upload runs.
az role assignment create --role "Storage Blob Data Contributor" --scope "$SCOPE" \
  --assignee-object-id "$(az ad signed-in-user show --query id --output tsv)" \
  --assignee-principal-type User
```

Check what the identity can reach. This must list one line, ending in `/containers/jobs`:

```bash
az role assignment list --assignee $PRINCIPAL --all --query "[].scope" --output tsv
```

Print the values for GitHub:

```bash
echo "AZURE_CLIENT_ID: $(az identity show --name jobmarket-collect --resource-group $RG --query clientId --output tsv)"
echo "AZURE_TENANT_ID: $(az account show --query tenantId --output tsv)"
echo "JOBS_ACCOUNT: $ACCOUNT"
```

### 2. The settings on GitHub

In the repository, open Settings, then Secrets and variables, then Actions:

| Kind | Name | Value |
| --- | --- | --- |
| Secret | `AZURE_CLIENT_ID` | printed above |
| Secret | `AZURE_TENANT_ID` | printed above |
| Variable | `JOBS_ACCOUNT` | printed above |
| Variable | `JOBS_CONTAINER` | `jobs` |

There is no password to store: GitHub proves to Azure which repository and branch is running.

To get an email when a run fails, open your own GitHub settings, then Notifications, then Actions,
and choose Email and "Only notify for failed workflows".

### 3. The first run

A new role can take up to ten minutes to work. Then open the Actions tab, choose Collect, then
"Run workflow" on `main`. After about 10 minutes the summary page shows the ads per source. Look
again the next day: the scheduled run should be there too.

## Upload runs collected by hand

Pack the runs on your computer, in the project folder. The archive lands in `data/`, which Git
ignores. It holds every run in `data/raw`, so first move away any run that should not be kept:

```powershell
tar -czf data/runs.tar.gz -C data raw
```

In Cloud Shell, choose "Manage files", then "Upload", and pick `runs.tar.gz`. Then, with `ACCOUNT`
set as above:

```bash
mkdir runs && tar -xzf runs.tar.gz -C runs
for files in "*.jsonl" "*run.json"; do   # run.json last: it marks a run as finished
  az storage blob upload-batch --account-name $ACCOUNT --destination jobs --source runs \
    --pattern "$files" --overwrite true --auth-mode login --only-show-errors --output none
done
rm -r runs runs.tar.gz
```

If it breaks off, repeat it: the files of a run never change, so sending them twice is harmless.
The next daily run loads the uploaded runs into the database.

## GitHub switches the schedule off

In a public repository, GitHub
[disables a schedule](https://docs.github.com/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)
after 60 days without activity. No run means no failure, so do not rely on an email.

- **How to notice:** the Actions tab shows a notice on the Collect page, and the newest run there is
  older than a day.
- **How to switch it on again:** choose "Enable workflow" on that page.
- **How to avoid it:** push a commit at least every two months. Merging Dependabot's monthly pull
  request is one.

## When a run fails

| Where | What it means | What to do |
| --- | --- | --- |
| Check every source | A source returned an error or no ads. The others are stored | Read the message, see below. If it fails again the next day, the source has probably changed |
| Sign in to Azure, "no matching federated identity record" | The identity does not trust this run | The run must be on `main`. If the repository was renamed, copy the subject in the error message into `az identity federated-credential update --name github-main --identity-name jobmarket-collect --resource-group zugzwang --subject ...` |
| Copy the database, "not authorized" | The role is missing or still new | Wait ten minutes and run it again, then check step 1 |
| Any storage step, once | Azure or the network had a problem | Run it again by hand. That day's ads were not stored, but most are still online |

The log never shows the message of a source's error, because it can quote an ad. The full message,
and the company boards that did not answer, are in the run's `run.json`. In Cloud Shell:

```bash
RUN=20261223T042300Z   # the name on the summary page
az storage blob download --account-name $ACCOUNT --container-name jobs --name raw/$RUN/run.json \
  --file run.json --auth-mode login --output none && jq .sources run.json
```

## The same steps on your computer

This needs the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) and `az login`
once. `pull` replaces your local database with the container's; `load` then adds the runs only you
have. Your raw files and the AI's answers stay.

```powershell
$env:JOBS_ACCOUNT = "zugzwanghistory12345"; $env:JOBS_CONTAINER = "jobs"
```

```powershell
uv run python deploy/daily.py pull
```

```powershell
uv run python deploy/daily.py load
```

`push` sends your finished runs and new AI answers to the container the same way.
