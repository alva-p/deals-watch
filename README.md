# deals-watch

Price watcher: scans public store APIs and RSS feeds on a schedule, keeps history in SQLite and serves a dashboard on `:8090`. Standard library only.

```sh
docker run -d -p 8090:8090 -v deals-data:/data ghcr.io/alva-p/deals-watch:main
```

CI comes from [alva-p/pipelines](https://github.com/alva-p/pipelines): ruff, CodeQL, gitleaks, then the image is built once, scanned with Trivy and pushed to GHCR. The [homelab](https://github.com/alva-p/homelab) pulls `:main` and rolls back if the new container is unhealthy.
