# Scheduled Amazon India and Flipkart checks

One operator enables [Search1API](https://s1.dev/docs/ecommerce/overview) for the installation. Signed-in buyers can search for products, compare matched listings and track a target price. Only explicit searches and scheduled checks spend the shared request allowance. History starts with the first observation.

## Windows setup

1. Obtain a private key from the [Search1API dashboard](https://app.s1.dev/). [Pricing](https://s1.dev/pricing) lists 100 starter credits with no card. Check your balance. No paid plan is configured by MarketHub.
2. Confirm permission for your use. Search1API documents scheduled price checks. Its [terms](https://blog.s1.dev/pages/terms) and [acceptable use policy](https://blog.s1.dev/pages/acceptable-use) do not establish unrestricted rights for public display, indefinite history, comparison, alerts or exports. Leave a listing off unless your permission covers the features in use. Observations persist until operator maintenance.
3. Stop the existing server on port 8000. Follow the README Python setup first on a new machine. Double-click Start-MarketHub.cmd and press 1 or run the following from PowerShell in the project folder.

```powershell
python -m backend --search1api
```

4. Enter your key at the hidden terminal prompt. Keep the terminal open. The flag selects the separate imports database for this process. The app can also read SEARCH1API_KEY from the server environment. Keep keys out of chat, shared folders, browser forms and source control.
5. Register at http://127.0.0.1:8000/#/register. The imports database starts empty and has separate accounts from the demo. In a second terminal use the same Python and project directory. Replace the sample address with your registered email. This command ends existing sessions for that account.

```powershell
python -m backend --search1api --promote operator@example.test
```

6. Sign back in as the administrator. Open **Administration > Search1API > Enable buyer search**. Review the permissions and credit notice, then choose **Enable search**. The setting persists in the imports database. Existing installations only need to restart the updated server in Search1API mode and enable the switch.
7. Sign in as a buyer and try a specific search such as **iPhone 15 128GB Black**. Search terms can be sent to the provider. Never include personal details. A full Amazon.in or Flipkart product link with pid is also supported for a single store. Public browsing, wishlist pages, navigation and refreshes read saved data only.
8. Select **View details**. Check the listing links, variant and time. Set a target under **Price alerts** and select **Track product**. Tracking without a target also works. Saving to the wishlist alone does not start checks. Each tracked listing is checked on the next eligible worker pass and then daily by default. All buyers tracking it share that schedule. When the last one stops, automatic checks stop. A price crossing triggers an in-app alert. Real email requires SMTP, verification and opt-in.
9. Use **Pause buyer search** to suspend searches and discovered schedules without deleting history. Provider controls under Intake pause individual stores. The server must stay running. Ctrl+C stops it. A normal start without --search1api does not make external API requests.

## What buyers see

A keyword search can fetch the first results page from [Amazon India](https://s1.dev/docs/ecommerce/amazon) and [Flipkart](https://s1.dev/docs/ecommerce/flipkart). MarketHub keeps up to 12 relevant, validated offers per store. It skips sponsored rows, unsupported links, mismatched identifiers and non-INR prices. Availability can be unknown. A search covers a sample of listings. Verify delivery costs, availability and the final price at checkout.

Pairs require equal normalized identifying attributes. Supported patterns include explicitly named Apple iPhones with capacity and colour, selected Android brands with a model, storage, explicit RAM and colour, and some concise model codes with colour. Marketing text, truncated names, incomplete specifications and ambiguous duplicates can leave listings separate. A matched pair is an inference from the listing data. Verify both store links before purchasing. No automatic merging of old, isolated records is attempted. If a matched detail response no longer establishes the signature, MarketHub keeps the earlier price and shows an error to the operator.

## Product photos and search relevance

The browser requests a photo directly from an approved store image host without sending the referring URL. A paired card can try the second offer if the first photo fails. An unavailable photo shows a package icon. To update earlier discoveries, repeat the original search while signed in. A returned SKU can gain its missing image without changing the last price, creating a new observation or triggering an alert.

When searching for phones, MarketHub recognizes common model and storage formats and filters out cases and covers unless requested. Amazon searches can omit a redundant Apple prefix or add a smartphone qualifier for selected models. A returned listing still has to match the original search. No additional search request is made. The audit log shows per-store counts including returned items, exclusions and image URLs. A result from just one store is possible. Each store may return different variants, and only supported exact matches are paired.

## Request costs and cache

A new keyword query uses at most two attempts. The separate **Check Amazon page 2** button makes up to one additional Amazon India request. It has its own cache and shares the same cap and cooldown. A store link uses at most one. The app checks Redis outcomes, then MongoDB outcomes and recent local matches per store. Successful searches are cached for six hours, empty searches for 15 minutes and failed searches for one minute. Identical simultaneous submissions share one operation. Stale untracked discoveries can update on later searches. Tracked prices are refreshed from product detail responses. Fresh uncached searches are limited to five per signed-in user and 20 across the installation per rolling minute, with up to three distinct searches in progress. Filters apply locally. If the API stops responding or credits run out, saved listings remain available with their last check time.

## Optional operator scheduling

The manual form under Search1API remains available for listings that should refresh regardless of buyer activity. Supply one store link or an independently verified pair with matching brand, model, variant, region and shared ID. Use the same identity when adding a second store later. A listing already in automatic tracking cannot also be scheduled manually. Use the per-listing pause control or the store switch under Intake.

## Cost and reliability

| Setting | Default | Effect |
|---|---|---|
| SEARCH1API_SECONDS | 86400 | Seconds between ordinary checks per listing, from 900 to 31536000 |
| SEARCH1API_LIMIT | 90 | Cumulative attempt ceiling per imports database. Increase the absolute total only after reviewing balance and charges |
| POLL_SECONDS | 5 | Worker wake interval. One listing per worker pass at most. FEED_SECONDS only controls files |

The [credit table](https://s1.dev/docs/essentials/credits-and-limits) lists one credit per successful product lookup. A pair checked daily uses two attempts per day, giving 45 complete rounds at the default limit if no other listings or errors consume attempts. The counter includes failed calls, survives restarts and never resets automatically. Other apps, other databases, restores and provider pricing changes are outside the local limit. Verify provider billing and auto top-up settings independently.

The worker reserves one attempt before network I/O. Calls use a fixed HTTPS host, bearer authentication, no redirects, a 28-second deadline and a 2 MB response limit. Other worker jobs may wait for one call. A pause blocks ingestion even if an in-flight request consumes a credit. The service must remain running. Missed history is never backfilled. See the admin tab for status and Audit for recent events.

- HTTP 401, 402 or 403 stops the connector. Check credentials and balance before restarting. The affected listing is due again on restart.
- HTTP 429 or Retry-After pauses all requests for at least 60 seconds and respects any longer valid delay. The affected listing stays on its regular schedule.
- Network errors, malformed data and identity mismatches preserve the previous observation. The next scheduled check retries. Pause repeated failures.
- The connector uses [Amazon product lookup](https://s1.dev/docs/ecommerce/amazon) with country=in and [Flipkart product lookup](https://s1.dev/docs/ecommerce/flipkart) by URL. It checks store, listing ID, selected variant and INR. Manual pairs rely on operator verification. Automatic pairs use the conservative rules above. It keeps approved HTTPS product image URLs and drops tracking parameters on product links, review text and conditional offers. A crossed-out list price is insufficient to establish MRP. Ambiguous stock stays unknown. There is no PIN-code or checkout-price guarantee.

Use one host and worker. No live credentials or prices were used in offline verification.
