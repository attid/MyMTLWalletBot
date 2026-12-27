# PWA container images

The PWA workflow tests the browser client and builds both images for changes
to the client, Dockerfile, workflow or justfile. Pull requests and manual
runs check the images without publishing. On main, each image goes to GHCR
after its HTTP smoke test passes.

| Network | Image | Optional Compose service | Local URL |
| --- | --- | --- | --- |
| Stellar public | `ghcr.io/attid/mmwb-pwa:latest` | `pwa` in `docker-compose.yml` | http://localhost:8080 |
| Stellar Testnet | `ghcr.io/attid/mmwb-pwa:testnet` | `pwa-testnet` in `docker-compose.testnet.yml` | http://localhost:8081 |

Select the service explicitly to run only the static client. Both profiles
are off by default. The Testnet gateway continues to serve the local
`pwa/build` directory with its existing API routes. Standalone images serve
static assets only on port 8080. They do not provide the wallet API.

Use separate HTTPS origins for the two networks in deployment. Never switch
networks on a single origin because service workers and browser storage
persist across deployments. The public network build is not a security
approval for use with real funds.
