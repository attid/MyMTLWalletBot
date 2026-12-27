# PWA container images

The PWA workflow tests the browser client and builds both images for changes
to the client, Dockerfile, workflow or justfile. Pull requests and manual
runs check the images without publishing. On main, each image goes to GHCR
after its HTTP smoke test passes.

| Network | Image | Optional Compose service | Browser URL |
| --- | --- | --- | --- |
| Stellar public | `ghcr.io/attid/mmwb-pwa:latest` | `pwa` in `docker-compose.yml` | https://app.eurmtl.me |
| Stellar Testnet | `ghcr.io/attid/mmwb-pwa:testnet` | `pwa-testnet` in `docker-compose.testnet.yml` | http://localhost:8081 |

Select the service explicitly to run only the static client. Both profiles
are off by default. The Testnet gateway continues to serve the local
`pwa/build` directory with its existing API routes. Standalone images serve
static assets only on port 8080. They do not provide the wallet API.

Use separate HTTPS origins for the two networks in deployment. Never switch
networks on a single origin because service workers and browser storage
persist across deployments. The public network build is not a security
approval for use with real funds.

## Deployment settings

The public Compose service defaults to `WALLET_ORIGIN=https://app.eurmtl.me`.
Terminate HTTPS at the reverse proxy, preserve the original Host header and
forward to 127.0.0.1:8080. Caddy checks the host and port. The proxy must
enforce HTTPS. For local public-network UI checks, set WALLET_ORIGIN to
`http://localhost:8080`. The standalone Testnet profile uses
`WALLET_TESTNET_STATIC_ORIGIN`. A bare image without WALLET_ORIGIN accepts
any Host. Network selection is fixed in each image.

The separate Testnet gateway uses `WALLET_TESTNET_ORIGIN` (default
`https://localhost:8443`) and `WALLET_TESTNET_RP_ID` (default `localhost`).
The gateway listens on 8443 with an internal CA. The API and device service
receive these settings as WALLET_ORIGIN and WALLET_RP_ID. Use a canonical
HTTPS origin without a trailing slash and its exact hostname as RP ID.
The API rejects mismatches. Keep WALLET_LINKING disabled unless the device
service is configured. The client reads same-origin capabilities before
offering pairing or recovery. Public-network builds never enable them.

Browser data and passkeys do not migrate to a new domain automatically.
Verify an encrypted file backup before changing origins. Persistent storage
is a best-effort request and does not protect against clearing site data.
