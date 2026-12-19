# SmartStrm Pro v0.5.3 GitHub Actions build

Push this directory to a GitHub repository. The workflow will:

1. pull `cp0204/smartstrm:v0.5.3`
2. extract `/app/SmartStrm`
3. patch `LicenseManager.is_licensed()` to always return `True`
4. rebuild the image and push it to GHCR

The image sets `TELEMETRY=false`, so the anonymous telemetry client is disabled.
The binary patch also hard-disables the remote checks:

- `LicenseManager._load_offline_license()` returns `None` (no local license/env parsing)
- `LicenseManager._request_online_license()` returns `None` (no request to `licenserver.0x69.win`)
- `LicenseManager.init()` returns `None` (no startup license log or verification calls)
- `Telemetry.is_enable()` returns `Py_False` (telemetry off even without env)
- `Telemetry.init_telemetry()` returns `None` (no telemetry scheduler/heartbeat)
- `LicenseManager.is_licensed()` always returns `Py_True`
- `templates/index.html` forces `license.valid=true`

The `LICENSE=` env var should stay empty. Cloud-drive OAuth and version update
checks are separate features and are not part of license verification.

## Push

```bash
cd smartstrm-gh-action
git init
git add .
git commit -m "build smartstrm pro image"
git branch -M main
git remote add origin https://github.com/<YOUR_GITHUB_USER>/<YOUR_REPO>.git
git push -u origin main
```

Or with GitHub CLI:

```bash
gh repo create <YOUR_REPO> --public --source=. --push
```

## Resulting image

```text
ghcr.io/<YOUR_GITHUB_USER>/smartstrm-pro:0.5.3
ghcr.io/<YOUR_GITHUB_USER>/smartstrm-pro:latest
```

## Pull and run

If the repository is private, log in first:

```bash
echo <GITHUB_TOKEN> | docker login ghcr.io -u <YOUR_GITHUB_USER> --password-stdin
```

Run:

```bash
docker pull ghcr.io/<YOUR_GITHUB_USER>/smartstrm-pro:0.5.3
docker run -d --name smartstrm-pro \
  -p 8024:8024 -p 8097:8097 \
  -v /volume1/docker/smartstrm/config:/app/config \
  -v /volume1/strm:/volume1/strm \
  ghcr.io/<YOUR_GITHUB_USER>/smartstrm-pro:0.5.3
```

## Manual workflow run

GitHub -> repository -> Actions -> `build-smartstrm-pro-image` -> Run workflow.

## Verify

```bash
docker logs --tail 50 smartstrm-pro
curl -s http://127.0.0.1:8024/api/license
```

Expected: `"valid":true`, and Pro features such as 302 proxy are available in the web UI.
