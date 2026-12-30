# Vermicelli release

A GitHub Action that records a release in [Vermicelli](https://github.com/namig7/vermicelli). It can also wait until a healthy deployment runs that release, and fail the job if none does.

```yaml
name: Release
on:
  push:
    branches: [main]

jobs:
  release:
    runs-on: ubuntu-latest
    steps:
      - uses: namig7/vermicelli-action@v1
        id: release
        with:
          url: https://vermicelli.example.com
          app-id: 1
          api-key: ${{ secrets.VERMICELLI_API_KEY }}

      - run: echo "Released $VERSION"
        env:
          VERSION: ${{ steps.release.outputs.version }}
```

The commit and the notes (a list of the pushed commits) are taken from the workflow. No checkout is needed.

## Before you start

1. In Vermicelli, open the application and create a release increment (Versions tab). Copy its API key.
2. In the repository on GitHub, open **Settings → Secrets and variables → Actions** and add the key as `VERMICELLI_API_KEY`.
3. The runner must reach your Vermicelli. If it is only available inside your network, use a [self-hosted runner](https://docs.github.com/actions/hosting-your-own-runners).

## Wait for the deployment

```yaml
      - uses: namig7/vermicelli-action@v1
        id: release
        with:
          url: https://vermicelli.example.com
          app-id: 1
          api-key: ${{ secrets.VERMICELLI_API_KEY }}

      # … your deploy step …

      - uses: namig7/vermicelli-action@v1
        with:
          url: https://vermicelli.example.com
          app-id: 1
          api-key: ${{ secrets.VERMICELLI_API_KEY }}
          version: ${{ steps.release.outputs.version }}
          environment: production
          wait: 900
```

With `version` the action creates nothing: it only checks that release.

## Inputs

| Input | Required | What it is |
|---|---|---|
| `url` | yes | Address of your Vermicelli |
| `app-id` | yes | Number of the application, from its address in Vermicelli |
| `api-key` | yes | API key of a release increment |
| `release-notes` | | What changed. Default: the text of the GitHub release, or else the pushed commits |
| `commit` | | The released commit. Default: the commit of the workflow |
| `version` | | Create nothing, only check this release |
| `wait` | | Seconds to wait for a healthy deployment. Default: `0` |
| `environment` | | Count only deployments of this environment: `development`, `testing`, `staging` or `production` |
| `require-commit` | | `true`: the deployment also has to report the released commit |

## Outputs

| Output | What it is |
|---|---|
| `version` | Number of the release |
| `status` | `verified`, `pending`, `failing`, `overdue` and so on. Empty when nothing was checked |
| `application-url` | Page of the application. Empty when only an existing release was checked |

## Good to know

- Running a job again records another release. To repeat only the check, use `version`.
- Workflows started by a pull request from a fork do not get secrets, so they cannot record a release.
- The action needs `bash`, `curl` and `jq`. GitHub's Linux and macOS runners have them.

## License

[MIT](LICENSE)
