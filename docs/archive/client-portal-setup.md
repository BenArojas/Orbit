# Legacy Client Portal setup

Historical reference only. Orbit now uses IB Gateway / TWS for product data.
Do not follow these steps to connect the current app. The retained lifecycle
implementation is in `backend/services/gateway.py` and `backend/services/ibkr.py`;
the former UI is in `src/components/gateway/` and is not mounted by the app.

### IBKR Gateway Setup

Orbit communicates with IBKR through the Client Portal Gateway on
`localhost:5001`. On first launch, click **"Set Up Gateway"** in the sidebar
— the app downloads a portable Java 17 runtime and the Gateway automatically
into `~/.parallax/gateway/`. No system Java required.

Authenticate with IBKR at `https://localhost:5001` when prompted.

> **Why the wrapper?**  `uvicorn --reload` doesn't always propagate shutdown
> signals to the worker — closing the terminal window in particular skips
> lifespan shutdown, leaving the IBKR Gateway JVM running on `:5001` as an
> orphan.  The wrapper traps `SIGINT/SIGTERM/SIGHUP` and kills any process
> listed in `~/.parallax/gateway/gateway.pid` before exiting.  If the
> wrapper itself is hard-killed, the next launch's pid-file recovery
> picks up the orphan and either adopts or replaces it cleanly.


## Legacy troubleshooting

The former Settings screen exposed Client Portal port-5001 process commands
and a factory-reset action for Java gateway session files. They do not apply to
IB Gateway / TWS and are no longer shown. Their implementation is preserved in
git at `e327468:src/pages/SettingsPage.tsx`; backend compatibility remains in place.
