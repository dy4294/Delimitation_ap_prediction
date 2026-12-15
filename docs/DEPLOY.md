# Hosting the dashboard on Streamlit Community Cloud

The model runs on your computer. Only the finished, read-only dashboard is hosted.

## What goes online

- The code of the `deploy` branch (this repo, which stays private on GitHub).
- One data file, `deploy/delimitation.duckdb`, made by `delim --export-dashboard`. It holds the latest
  successful result of every stage for every scenario, plus the cleaned (silver) tables. Raw (bronze) files are
  never included. Everything is aggregated (booths, villages, mandals); no names or voter IDs (golden rule 7).
- Packages: `app/requirements.txt` (pinned to the versions tested locally; `duckdb` must match the version
  that wrote the file).

## Who can see it

Config `decisions.audience: internal`. Keep the app **private**: Community Cloud allows one private app per
account, and only people you invite by email (or GitHub collaborators) can open it. Making it public is a
separate decision for the owner.

## First deployment

1. On your computer: `.venv/bin/python -m delimitation.pipeline --export-dashboard`
   (writes `deploy/delimitation.duckdb` and prints its size; GitHub refuses files over 100 MB).
2. The file is committed to the `deploy` branch together with the code.
3. Go to https://share.streamlit.io, sign in with GitHub, allow it to read `dy4294/Delimitation_ap_prediction`.
4. "Create app" → "Deploy a public app from GitHub" form: repository `dy4294/Delimitation_ap_prediction`,
   branch `deploy`, main file `app/Home.py`. Advanced settings: Python 3.12. Deploy.
5. App settings → Sharing → "Only specific people can view this app" → invite viewers by email.

## Updating it after a new run

1. Run the pipeline as usual (`scripts/rebuild.sh ...`), check it locally.
2. `.venv/bin/python -m delimitation.pipeline --export-dashboard`
3. Commit the new `deploy/delimitation.duckdb` and the latest code to the `deploy` branch and push.
   Community Cloud redeploys automatically when the branch changes.

## Differences from the local dashboard

- No theme colours (the local script sets them with flags; a `.streamlit/config.toml` stopped Streamlit 1.68
  on macOS, so there is none) and the default toolbar.
- The free tier has about 1 GB of memory and sleeps after a few days without visitors (the first visit wakes it).
