# Shared

What the [web app](../README.md#web-app) and the [school finder](../school-finder/) both use. They run as one AWS stack, with one API.

| Path | What it is |
|---|---|
| `pipeline.yaml` | Deployment pipeline: a push to `main` builds the template and deploys it. See [option 3](../README.md#option-3-deploy-on-every-github-push) |
| `buildspec.yml` | What the pipeline runs on each push: build the template, deploy it, clear the cached pages |
| `template.tpl.yaml` | Source of the AWS template, with placeholders |
| `build.py` | Puts the code, pages and icon into the template |
| `bus-stop-finder.yaml` | **Generated** by `build.py`. Do not edit by hand |
| `app.py` | API Lambda code, for both pages, the command line and the MCP servers |
| `datafn.py` | Copies LTA's bus lists to S3, for new Lambdas |
| `keyfn.py` | Custom resource: creates or reads the API key in Parameter Store |
| `pagefn.py` | Custom resource: uploads the pages and icon to S3 |
| `lambda_code.py` | Puts the MRT and LRT data from `bus-index.html` into the API code, for `build.py` and the hosted MCP server |
| `apple-touch-icon.png`, `icon.svg` | Home screen icon and its source |

After changing a page or anything here, run `python3 shared/build.py` from the folder above and commit the regenerated `bus-stop-finder.yaml`.
