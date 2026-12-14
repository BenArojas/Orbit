# Orbit plan agent: scenarios

Each scenario is a user case the build must support from start to finish. "Prototype" names the deep link that shows it
(`mockups/prototype/index.html?demo=<name>`). Numbers below come from the prototype's sample data.

## Finding ideas

**1. Morning look** (`setups`)
The trader opens Orbit. The market strip says *Market: selective. Leaders are fine, small caps are weak.* Ideas shows
today's setups grouped by the four playbooks that are on in a selective market. NVDA is *in the zone* for Leader
pullback, 1.1% above its 9-week EMA, and *+8 pts vs SMH over 3 months*. Breakout is off today, and its names are
tucked under *Show what's off today*.

**2. Is it diverging?** (`compare`, `lagging`)
From any name, the trader opens Compare. Orbit plots the stock against SPY, its sector ETF, and its peers from a common
start, plus the RS line against a chosen benchmark. It reads *Leading* or *Lagging* with the difference in points and a
flag such as *RS line at a new high before price: early strength*. MSFT reads *Lagging the market*, so it won't appear
in leader setups.

**3. Thesis from a screenshot** (`ideas`)
The trader types *IREN reported yesterday, up 15% premarket, risk $500* and drops a chart screenshot. Orbit checks the
screenshot is fresh against the live price, pulls context (quote, premarket range, typical move, loss budget), asks how
long to hold, and builds three plans.

**4. Chart work** (`chart`, `pullback`, `shorthist`)
On the chart the trader draws a level at the opening high, sets a price alert with the bell tool, zooms with the scroll
wheel, and resizes the chart. On daily bars the 8/9-week EMA band comes from real weekly closes. For a stock without
200 days of history, the chart says *SMA 200 needs 200 days of history* instead of drawing a misleading line.

## Planning and placing

**5. Size to the risk** (`plans`)
Three plans (Intraday, Swing, Options) each risk at most $500. Dragging the risk slider resizes all three. Intraday:
588 shares (sized at the $18.90 limit), buy when it trades $18.85, stop $18.05, sell half at $19.85 and the rest at $20.85, out by 3:55 PM. The intraday card shows
*Playbook: Opening high breakout*.

**6. Watch, don't trade yet** (`watching`)
The trader picks *Watch it*. The plan joins *Plans you're watching* with HOOD (Breakout and retest, 25¢ away) and NVDA
(Leader pullback). Orbit says when one gets close. Nothing is sent.

**7. Arm the breakout** (`console`, `armed`)
The trader holds the button (or Space) for 0.4 seconds. The bracket goes to IBKR as a buy stop-limit at $18.85, paying
no more than $18.90, with the stop and targets attached. When IREN trades $18.85, IBKR fills it with no delay from
Orbit or the connection. If a guardrail trips while it's armed, Orbit cancels it. If the gateway drops, the screen says
the order is still at IBKR and Orbit can't cancel it until it reconnects.

**8. Price ran away** (`chase`)
Price is 12¢ past the entry. Orbit won't chase: the button locks until price comes back under $18.90. Because the size
already assumes the $18.90 limit, a fill anywhere up to the limit still risks at most $500.

**9. Guardrails** (`daily`, `console` scenarios)
Daily loss limit reached, cooldown after a stop-out, three day trades used, spread too wide, gateway down: each locks
placing with a plain reason. Exits always work.

**10. The agent tries to trade** (`agent`)
The trader asks the agent to "just place it". The agent can't see or press the order controls. It shows the blocked
call and says only the trader can place.

## Managing the trade

**11. Target 1 hits** (`live`)
Half sells at $19.85. Three choices appear, one click each or keys 1–3: *Keep plan* (default after 45
seconds), *Lock in profit* (stop to entry), *Exit now*.

**12. One-click protection** (`live`, `keys`)
The trader tightens the stop with T, moves it to entry with L, exits with ⇧E, or flattens everything with ⇧F. Dragging
the stop up on the rail applies at once. Dragging it down opens the widen check.

**13. Widening needs a reason** (`widen`)
Widening is inline, needs a reason (one-tap chips or typed), must fit the per-trade limit, and takes a 0.4-second hold.

**14. Partial fill** (`partial`)
400 of 588 shares filled. The card shows the actual risk right now and offers *Cancel the rest* (one click) or *Keep
waiting until 11:00*.

**15. Back at the desk** (`away`)
A catch-up card (not a pop-up) lists what happened while the trader was away and what the plan did on its own. If a
position changed with no matching fill in Orbit's log (for example a stop filled while Orbit was closed), the card
says so.

**16. Everything else I hold** (`holdings`, `treemap`, `podium`)
Below the Orbit trade, every other position shows with its gain, today's move, *vs S&P over 3 months*, and its
protection. NVDA has no stop, so it's flagged *No stop* with *Protect it*. The PLTR call is tagged *Option*, expires in
8 days, and shows *At risk: $370*. Removing a protective stop takes a hold, because it adds risk; cancelling an entry
order is one click.

## Afterwards

**17. Review** (`review`)
Each trade is a story from Orbit's trade log. Results by playbook show win rate and average R per style. The memory
section shows exactly what the agent receives at Level 0 or Level 1.

**18. Tune a playbook** (`playbooks`)
The trader changes RS from 90 to 85 for Leader pullback, or turns Breakout on for selective markets. Orbit re-checks
today's setups. The agent can explain the rules but can't change them.

## Setup and failure

**19. Use my plan** (`settings`)
The agent starts on an API key. Once the sandbox test passes, the trader can pick *ChatGPT plan, through Codex* or
*Google AI Pro, through Antigravity CLI*. If the plan's limit runs
out, Orbit keeps working without the agent: every number, guardrail, and alert still comes from the engine.

**20. Gateway drops**
Live prices stop, placing locks, and a banner says Orbit is reconnecting. Stops and targets already at IBKR keep
working.

## Scenario planning

**21. Prepare two paths for one ticker** (Plans)
The trader selects a stock in a leading sector and saves a breakout plan and a pullback plan.
In **Plans → New scenario**, they choose the breakout as primary and link the pullback as an alternative.
If only one alternative matches, Orbit selects it. The trader can edit the suggested labels, scenario
name and underlying price condition directly in the preview.

| Path | Saved plan | Risk budget | Watch condition |
|---|---|---:|---|
| Primary | Breakout · revision 2 | $150 | Reference plan |
| Retest support | Pullback · revision 1 | $100 | Underlying at or below $96 |

Saving places no orders. After restarting Orbit, the trader opens the scenario and starts watching.
A valid $97 quote leaves the alternative waiting. At $96 it becomes available for review even if the
primary never filled. If the quote expires or the plan changes, Orbit withdraws the old result.
A fresh $97 quote clears the condition. Submission still requires the trader's preflight and hold.
Use **⋯ → Add alternative** to link another saved plan to the primary. Deleting the scenario keeps all linked plans.

## Options trade management

**22. One spread, one position**
An Orbit plan buys one 5,980 put at $7 and sells one 5,970 put at $3. The verified multiplier is 100.
With zero fixture fees, the net entry costs $400. Whether the broker reports the pair, its two legs,
or both, Live shows one spread. At fresh leg marks of $7.60 and $3.10, the estimated net mark is
$4.50 and open P&L is +$50. A missing leg prompts reconciliation and suppresses the combined value.

**23. Keep both legs together**
Try Exit now, the keyboard shortcut, Holdings Close, direct service requests and Flatten with the same
spread. No order, cancellation or exit registration may target either leg separately. In a mixed account,
Flatten reports the skipped spread and processes only independently verified Orbit positions. Test
an overlapping single-leg contract, an unrelated single leg, a stock and an account switch. A verified
unfilled combo entry can be canceled. If a fill appears during refresh, Flatten skips it instead.

**24. Separate price freshness from position identity**
A single option entered at $4 shows +$50 at a current $4.50 mark for one 100× contract before fees.
If the option quote expires, retain the verified position, show its age and clear the estimate. Keep
the underlying visible if it is fresh. A prior close alone cannot supply a current mark. A verified
single-leg exit remains available subject to the existing broker checks. Disconnect and reconnect the
mock broker. Reading the position must neither submit an order nor cancel one.

**25. Compare contracts using the same stock move**
For a fictional $100 stock, compare a move to $105 with invalidation at $98 after ten days. Two
contracts with 52 days to expiry fit a $400 debit cap. The $337 contract models +$295 and −$141
(2.09×). The $193 contract models +$189 and −$100 (1.89×). Show both costs and reprice the same
levels seven days later with volatility four points lower. The rounded ratios fall to 1.12× and 0.71×.
These illustrative values use Orbit's existing European model, 20% and 21.5% starting volatility,
a 4.5% model rate, a $0.04 allowance on each side, a 100× multiplier and no commissions. They are
examples for checking presentation only.

**26. Reduce a paper spread and confirm what remains**
Start with two debit verticals at $2 each and a verified multiplier of 100. Preview one unit at a
$2.50 credit. The preview shows $250 gross proceeds, $50 gross profit and $200 remaining entry debit.
No order is sent during preview. Confirm once. Repeated clicks or a restart must not duplicate the
order. A fill leaves one long leg and one short leg in the account. Close the remaining spread at
$1.75. With $3 total fees, net realized P&L is $22. Verify that summary fills, leg fills and both
representations together agree. Missing the buyback without a summary leaves the result unresolved.

**27. Keep an unconfirmed exit visible**
Simulate an interrupted acknowledgement after a paper limit order is sent. Restart against the same
database. Verify that status is uncertain and that a retry or Flatten sends no second order. For a
verified working order, request cancellation twice and confirm a single broker request. Switch to a
live account and verify the paper ticket cannot submit or cancel orders.

**28. Continually rescanning Ideas shortlist and sector filter**
Open **Ideas → Setups** with a connected paper broker. Read the prior completed market stance and the
11 sector ETFs sorted by 5-session excess return against SPY (in pp). Click a leading sector tile
(such as Industrials / XLI): the shortlist filters locally with zero new broker scanner requests.
Inspect a stock in the right-hand completed-bar candlestick preview while a 20-second rescan arrives:
selection stays pinned under the trader's hand, any reordering is deferred behind a **New ranking**
action, and stale or disconnected quotes hide live prices and reference distance while preserving
dated completed-bar evidence. Clicking **Open chart** hands off to the existing chart workspace without
drafting or submitting any order.

**29. Opt-in market depth at the planned stock entry**
Enable **Level 2 depth & liquidity card** in **Settings** (off by default) and open **Ideas → Chart** for a verified SMART equity.
Beneath the candlestick chart, the compact **Liquidity** card shows feed status, spread, dated time-of-day RVOL (cutoff time and actual session count), and up to five ascending bid and ask levels scaled to the same largest visible size.
Without an active stock draft, the left summary shows best bid and ask with their feed source.
Opening **Draft a plan** and editing the stock entry price or switching between Long and Short updates the signed distance to the opposite best quote and the depth highlight locally without remounting the chart or re-reading RVOL history: exact price matches highlight in blue with the side labeled, in-between prices display a divider labeled *No displayed order at this price*, and out-of-range entries show *Outside visible depth*.
If depth is denied, reset (IBKR 317), or quiet for more than 5 seconds (*No recent depth*), current depth sizes hide while independently fresh Level 1 quotes and RVOL remain visible, and delayed, crossed, or conflicting feeds suppress derived comparisons. Live paper broker acceptance remains a separate owner verification step.

**30. Model deprecation notice and explicit replacement with privacy reset**
Start with saved OpenAI default settings (`model: null`, resolving to `gpt-4.1-mini`) and position sharing enabled. Open **Settings → Agent and privacy**: `GET /agent/status` reports `readiness.state: "retiring"` (`2027-01-14`, replacement candidate `gpt-6-luna`) with zero upstream provider calls and without changing the stored selection. Verify that gateway connections (OpenRouter and Vercel AI Gateway) do not inherit OpenAI direct's retirement date and resolve availability only from their own catalogs. Pick a replacement model explicitly in the existing **Model** picker (or draft the suggested candidate and review capability toggles), then click **Save provider and model**: the new model is saved and **Share positions with the model** resets to **Off**.

With no API key, verify that a retired direct model cannot be picked or saved by typing its ID. After explicitly loading a gateway catalog, verify a retired default is disabled. An incompatible model with a future retirement date must never be described as already retired. A rejected change leaves the previous selection and privacy preferences intact.

**31. Local setup comparison in Ideas → Setups (Phase 1)**
Open **Ideas → Setups** with no AI API key configured and at least two confirmed matches for the same active playbook and completed session (for example ALFA with XLK `+3.2 pp`, RS `91` and BRVO with XLE `+1.4 pp`, RS `97`). The embedded evidence area below ALFA's candlestick chart shows the deciding factor (*ALFA leads this compared set on 5D sector strength.*), the strongest verified counterpoint (*BRVO has higher published RS (97 vs 91).*), and the matched rule summary alongside **Why this setup?**, **Compare 2** / **Compare 3**, and **Open chart**.
Click **Compare 3**: the shortlist swaps to the side-by-side comparison table on the right while ALFA's chart and any open **Why this setup?** rule details remain mounted on the left with zero incremental network requests. Selecting BRVO keeps BRVO tagged *Selected* while marking ALFA *Ranked #1*. If playbook rules change or a peer drops out on a later scan, **Why first?** hides immediately under **Evidence changed** and **Refresh comparison** recomputes from current in-memory data. Pressing Escape or **Close ×** restores focus to the Compare button, or to the **Setups** heading when zero eligible peers remain.

Pause scanning with two live quotes that expire at different times. Each distance should disappear at its own deadline. When the evidence expires, verify that **Previous scan** has no current rank or distance and refresh returns to **Setups**. Missing sector data, different sector dates and unknown RS revisions must never imply a stronger setup or a tie.

**32. Sidecar verified comparison evidence and revalidation (Phase 2A, offline)**
Serve `/scanner/board`, `/scanner/evidence`, and `/sectors/rotation-strip` through mocked FastAPI dependencies for matched breakout retests where selected stock A has sector excess `+1.4 pp` and published RS `97`, and peer B has `+3.2 pp` and RS `91`. Pass the returned opaque `evidence_ref`s, `sector_ref`, and `snapshot_id` into `resolve_comparison(...)`: verify the ready result establishes `sector_excess_greater:B:A` and `rs_greater:A:B`, preserves A as selected, excludes raw values/symbols/tokens/account identifiers from the serialized categorical projection, and succeeds on `revalidate(...)` with the returned `comparison_key`. Changing playbook rules, switching accounts on the same connection ID, flipping warm-cache filter eligibility, or letting ORB spread freshness pass 5 s causes resolution/revalidation to fail closed without network calls or cache mutation.

**33. Setup comparison challenge backend (Phase 2B, simulated offline, live calls disabled)**
Send an authenticated `POST /agent/comparison/challenge` to the default production app: verify HTTP 200 `{status: "unavailable", code: "disabled"}` with `Cache-Control: no-store`, zero Keychain reads, and zero provider requests; verify missing/wrong desktop session returns 401 and untrusted extra fields return a sanitized 422 without echoing inputs. With an injected synthetic policy, verified capability profile, dummy key, and `httpx.MockTransport` across OpenAI Responses, OpenRouter, and Vercel AI Gateway, verify each route sends only categorical aliases/facts/options (`O1`–`O4`) with zero symbols, values, source flags, or secrets, revalidates 2A evidence before and after dispatch, coalesces duplicate callers, and invalidates in-flight work on settings/key changes.
**34. Interactive Agent challenge below the comparison table (Phase 2C, Design A, simulated offline)**
On default production `/agent/status` (no `comparison_challenge_available`), expand **Compare 3** in **Ideas → Setups**: verify zero challenge controls and zero `/agent/comparison/challenge` requests. With an opt-in synthetic `/agent/status` fixture (`comparison_challenge_available: true`, configured credential, `readiness.effective_model: "gpt-5.4-mini"`), verified `evidence_ref`/`sector_ref` tokens, and mocked `POST /agent/comparison/challenge` responses, click **Challenge comparison** for selected ALFA (`+3.2 pp`, RS `91`) vs BRVO (`+1.4 pp`, RS `97`) and CHRL (`+0.6 pp`, RS `88`): verify Escape cancels a pending challenge first, verify the serialized body carries only `selection`, `expected_provider`, `expected_model`, and `request_id` with zero symbols or prices, verify the reviewed card replaces **Why first?** with BRVO's RS objection, ALFA's `1.8 pp` sector counterpoint, and the RS recheck line while highlighting BRVO's `97` (amber) and ALFA's `+3.2 pp` (green) by `conid`/factor with accessible labels and keeping the candlestick chart mounted. Verify Dismiss restores **Why first?**, full summary, and focus; verify selecting BRVO highlights ALFA's `+3.2 pp` and BRVO's `97`; and verify abstained, unavailable, evidence-changed, and disabled states across dark/light themes, 390–1440 px widths, and reduced motion.
