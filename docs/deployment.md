# GitHub and deployment

StockLens is a small monorepo with two deployable pieces:

- `apps/web` is the Next.js dashboard and is suitable for Vercel.
- The Python API and its validated run artifacts are packaged by `Dockerfile.api` and are suitable for Render.

Vercel should host the dashboard and Render should host the API. Vercel's project root must be `apps/web`; the Python API is not a good Vercel Function because it needs pandas, LightGBM, parquet files, and a generated validated run.

## What belongs in GitHub

Commit source code, tests, documentation, lockfiles, the seven supplied CSV inputs in `data/`, `Dockerfile.api`, `render.yaml`, `.dockerignore`, `.gitattributes`, and `.github/workflows/ci.yml`.

Do not commit `.venv/`, caches, `apps/web/node_modules/`, `apps/web/.next/`, `.env` files, or `outputs/`. Outputs are generated artifacts and are recreated by the API image build. Never commit API keys or other secrets.

The supplied data files are currently below GitHub's 100 MB per-file hard limit. If the data is replaced with real or confidential data, remove it from Git history and store it privately instead.

## GitHub upload from PowerShell

Create an empty repository on GitHub. Do not initialize it with a README, license, or `.gitignore` because this folder already contains them.

From `E:\Stock Lens`:

```powershell
git init
git branch -M main
git add .
git status --short
git commit -m "Prepare StockLens for deployment"
git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPOSITORY.git
git push -u origin main
```

Replace the remote URL with your repository URL. If Git asks for credentials over HTTPS, use GitHub authentication or GitHub CLI; do not paste a password into Git.

Before pushing, check that the staged file list does not contain `.env`, `outputs/`, `node_modules/`, `.next/`, or `.venv/`.

## Deploy the API on Render

1. Push the repository to GitHub.
2. In Render, choose **New → Blueprint** and select the GitHub repository.
3. Render will read the root `render.yaml`, build `Dockerfile.api`, and run the API on the Render-assigned `PORT`.
4. When prompted for `STOCKLENS_ALLOWED_ORIGINS`, temporarily enter the Vercel URL if already known, or update it after Vercel deployment. Use the exact origin, such as `https://stocklens.vercel.app`, with no trailing slash.
5. Copy the deployed API URL, for example `https://stocklens-api.onrender.com`.

The Docker build runs the full validated pipeline and stores its outputs inside the image. That build needs more memory and time than a tiny hobby service; if Render's free instance cannot complete it, use a paid instance with more memory or build the image in CI and deploy the image instead.

The Render health check is `/api/health`.

## Deploy the dashboard on Vercel

1. In Vercel, choose **Add New → Project** and import the same GitHub repository.
2. Set **Root Directory** to `apps/web`.
3. Keep the framework as **Next.js**. Use `pnpm install --frozen-lockfile` as the install command and `pnpm build` as the build command if Vercel does not detect them automatically.
4. Add the production environment variable:

   `NEXT_PUBLIC_STOCKLENS_API_URL=https://stocklens-api.onrender.com`

5. Deploy the project and copy its production URL.
6. Return to Render and set `STOCKLENS_ALLOWED_ORIGINS` to that exact Vercel production URL, then redeploy the API.

Vercel preview URLs are different origins. For preview testing, add the specific preview origin to the Render variable temporarily or use a separate preview API setting. Do not use `*` for production unless you deliberately accept an open browser API.

## Local deployment check

```powershell
uv sync --extra dev
pnpm --dir apps/web install --frozen-lockfile
uv run stocklens run
uv run stocklens serve --root . --host 127.0.0.1 --port 8000
```

In another PowerShell window:

```powershell
pnpm --dir apps/web dev
```

Then open `http://localhost:3000`.
