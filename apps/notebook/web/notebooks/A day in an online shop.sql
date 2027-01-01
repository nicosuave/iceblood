/* md
# A day in an online shop

On Sunday, January 31, 2021, Google's Merchandise Store recorded **26,489 events** from **2,546 visitors** in a single public Google Analytics 4 export. Every row carries nested fields: `event_params` is a map from key to typed struct, `items` is a list of product structs, and `device`, `geo`, and `traffic_source` are structs.

Google obfuscated this sample before publishing it. Every purchase records `$0` revenue and `(not set)` for its transaction ID and purchased items, and traffic attribution masks many sources as `<Other>` or `(data deleted)`. Everything leading up to checkout, from page views and scrolls to carts and session timings, is still intact.

Run a cell with *Ctrl* or *Cmd* and *Enter*, or press **App** at the top to see the charts without the SQL.
*/
;

-- @day_totals [January 31, 2021 in four numbers]
-- metric { y: ["events", "visitors", "sessions", "buyers"] }
SELECT count(*) AS events,
       count(DISTINCT user_pseudo_id) AS visitors,
       count(DISTINCT user_pseudo_id || '-'
         || event_params['ga_session_id'].int_value::varchar) AS sessions,
       count(DISTINCT user_pseudo_id) FILTER (event_name = 'purchase') AS buyers
FROM google.ga4_obfuscated_sample_ecommerce.events_20210131;

/* md
## 1. From 2,499 browsers to 17 buyers

Almost everyone who loads a page leaves without ever opening a product. Of **2,499 visitors** with a `page_view`, **1,960 leave without viewing an item**, 441 view an item without adding to cart, 44 add to cart without starting checkout, 20 drop before payment, and 17 leave after payment info, leaving **17 buyers** (0.68% of page viewers).
*/
;

-- @funnel [Where visitors drop out on January 31, 2021]
-- waterfall { x: "step", y: "change" }
WITH counts AS (
  SELECT count(DISTINCT user_pseudo_id) FILTER (event_name = 'page_view') AS pv,
         count(DISTINCT user_pseudo_id) FILTER (event_name = 'view_item') AS vi,
         count(DISTINCT user_pseudo_id) FILTER (event_name = 'add_to_cart') AS ac,
         count(DISTINCT user_pseudo_id) FILTER (event_name = 'begin_checkout') AS bc,
         count(DISTINCT user_pseudo_id) FILTER (event_name = 'add_payment_info') AS ap,
         count(DISTINCT user_pseudo_id) FILTER (event_name = 'purchase') AS pu
  FROM google.ga4_obfuscated_sample_ecommerce.events_20210131
), steps AS (
  SELECT UNNEST([
    {'ord': 1, 'step': 'Viewed a page', 'change': pv},
    {'ord': 2, 'step': 'No item viewed', 'change': vi - pv},
    {'ord': 3, 'step': 'No cart add', 'change': ac - vi},
    {'ord': 4, 'step': 'No checkout', 'change': bc - ac},
    {'ord': 5, 'step': 'No payment', 'change': ap - bc},
    {'ord': 6, 'step': 'No purchase', 'change': pu - ap}
  ], recursive := true)
  FROM counts
)
SELECT step, change
FROM steps
ORDER BY ord;

/* md
Traffic runs around the clock because visitors arrive from across the globe. Events stay between 798 and 1,539 per UTC hour, peaking at **22:00 UTC** (1,539 events from 150 visitors) and **23:00 UTC** (1,446 events from 163 visitors).
*/
;

-- @hourly [Events and distinct visitors by UTC hour, January 31, 2021]
-- area { x: "hour", y: "events", xLabel: "UTC hour" }
SELECT hour(to_timestamp(event_timestamp / 1000000.0)) AS hour,
       count(*) AS events,
       count(DISTINCT user_pseudo_id) AS visitors
FROM google.ga4_obfuscated_sample_ecommerce.events_20210131
GROUP BY ALL
ORDER BY hour;

/* md
## 2. Rebuilding sessions from nested params

GA4 does not store a session table; it stamps `ga_session_id` inside the `event_params` map on every event. Grouping by `(user_pseudo_id, event_params['ga_session_id'].int_value)` rebuilds all **2,849 sessions**.

The gap in attention is huge. **Browsing-only sessions record a median of 4.8 seconds of active engagement** (`engagement_time_msec`). Sessions that add to cart jump to a median of **142.7 seconds**, and buying sessions reach **396.8 seconds** (nearly seven minutes of active engagement).
*/
;

-- @session_engagement [Active engagement time per session in seconds, by outcome]
-- box { x: "outcome", y: "seconds", showOutliers: false }
WITH sess AS (
  SELECT user_pseudo_id,
         event_params['ga_session_id'].int_value AS sid,
         round(coalesce(sum(event_params['engagement_time_msec'].int_value), 0) / 1000.0, 1)
           AS seconds,
         bool_or(event_name = 'purchase') AS bought,
         bool_or(event_name = 'add_to_cart') AS carted
  FROM google.ga4_obfuscated_sample_ecommerce.events_20210131
  GROUP BY user_pseudo_id, sid
)
SELECT CASE
         WHEN bought THEN '3 Bought'
         WHEN carted THEN '2 Carted only'
         ELSE '1 Browsed only'
       END AS outcome,
       seconds
FROM sess
WHERE seconds <= 2500;

/* md
## 3. How fast buyers move through the funnel

`MATCH_RECOGNIZE` scans each session's event stream in timestamp order and matches the sequence `view_item`, `add_to_cart`, `begin_checkout`, `purchase`. Here are the **12 fastest completed sessions** of the day.

The quickest buyer went from first item view to purchase in **2.5 minutes** (0.3 min to cart, 1.4 min to checkout, 0.8 min to pay). Once checkout begins, most buyers finish in one to four minutes; the outlier in Singapore took **18.9 minutes** inside checkout.
*/
;

-- @funnel_minutes [Minutes per funnel stage for the 12 fastest buyer sessions]
-- bar { x: "buyer", y: ["view to cart", "cart to checkout", "checkout to buy"], sort: "none", stacked: true }
WITH ev AS (
  SELECT user_pseudo_id,
         event_params['ga_session_id'].int_value AS sid,
         event_timestamp / 60000000.0 AS mins,
         event_name,
         geo.country AS country
  FROM google.ga4_obfuscated_sample_ecommerce.events_20210131
  WHERE event_name IN ('view_item', 'add_to_cart', 'begin_checkout', 'purchase')
), matched AS (
  SELECT *
  FROM ev
  MATCH_RECOGNIZE (
    PARTITION BY user_pseudo_id, sid
    ORDER BY mins
    MEASURES
      any_value(country) AS country,
      round(first(c.mins) - first(v.mins), 1) AS "view to cart",
      round(first(k.mins) - first(c.mins), 1) AS "cart to checkout",
      round(first(p.mins) - first(k.mins), 1) AS "checkout to buy",
      round(first(p.mins) - first(v.mins), 1) AS total_min
    ONE ROW PER MATCH
    PATTERN (v any_ev* c any_ev* k any_ev* p)
    DEFINE
      v AS event_name = 'view_item',
      c AS event_name = 'add_to_cart',
      k AS event_name = 'begin_checkout',
      p AS event_name = 'purchase',
      any_ev AS true
  )
)
SELECT row_number() OVER (ORDER BY total_min) || ' ' || CASE country
         WHEN 'United States' THEN 'US'
         WHEN 'South Korea' THEN 'S. Korea'
         WHEN 'Netherlands' THEN 'NL'
         ELSE country
       END AS buyer,
       "view to cart", "cart to checkout", "checkout to buy"
FROM matched
ORDER BY total_min
LIMIT 12;

/* md
## 4. Inside one visitor's 11-minute journey

Follow one shopper from Japan (`21818790.8215652903`, on desktop) from arrival to confirmation. They landed on `Home`, scanned `Google Cloud` and `Campus Collection`, added a journal on the `Sale` page at minute 2.16, browsed `Google` drinkware and `Lifestyle` for five more minutes, started checkout at minute 7.29, and completed the purchase at minute 10.12.
*/
;

-- @one_journey [Sections visited by one desktop buyer in Japan, minutes from arrival]
-- range { x: "start_min", xEnd: "end_min", y: "section", label: "milestone" }
WITH ev AS (
  SELECT event_timestamp, event_name,
         split_part(event_params['page_title'].string_value, ' | ', 1) AS section,
         round((event_timestamp - min(event_timestamp) OVER ()) / 60000000.0, 2) AS min_in
  FROM google.ga4_obfuscated_sample_ecommerce.events_20210131
  WHERE user_pseudo_id = '21818790.8215652903'
)
SELECT section, min(min_in) AS start_min, max(min_in) AS end_min,
       coalesce(string_agg(DISTINCT CASE
         WHEN event_name IN ('add_to_cart', 'begin_checkout', 'purchase') THEN event_name
       END, ', '), '') AS milestone
FROM ev
GROUP BY section
ORDER BY start_min;

/* md
Look at the commerce events from that exact session and you see Google's obfuscation kick in mid-funnel. During `view_item` and `add_to_cart`, the `items` list holds real product names (`Android Large Trace Journal Black`, `Google Blue Stojo Cup`). The moment `begin_checkout` and `purchase` fire, the item name becomes `(not set)` and `revenue $` is `0.0`.
*/
;

-- @journey_milestones [Commerce events from that single buyer session]
WITH full_sess AS (
  SELECT event_timestamp,
         round((event_timestamp - min(event_timestamp) OVER ()) / 60000000.0, 2) AS min_in,
         event_name,
         split_part(event_params['page_title'].string_value, ' | ', 1) AS page,
         len(items) AS items_len,
         items[1].item_name AS first_item,
         ecommerce.purchase_revenue_in_usd AS rev
  FROM google.ga4_obfuscated_sample_ecommerce.events_20210131
  WHERE user_pseudo_id = '21818790.8215652903'
)
SELECT row_number() OVER (ORDER BY event_timestamp) AS step,
       min_in AS "min in", event_name AS event, page,
       items_len AS "items len", first_item AS "first item", rev AS "revenue $"
FROM full_sess
WHERE event_name IN ('view_item', 'add_to_cart', 'begin_checkout', 'add_payment_info',
                     'purchase')
ORDER BY event_timestamp;

/* md
## 5. What was really in the carts

Notice `items len` = **12** on that buyer's `add_to_cart` row above: the storefront attaches the surrounding product grid alongside the one item clicked, leaving `quantity` null on the other eleven. Filtering each array with `list_filter(items, lambda x: x.quantity IS NOT NULL)` before `UNNEST` extracts only the products actually added to a cart. **Zip hoodies (10 adds), charcoal caps (8 adds, 17 units), and green sweatshirts (7 adds)** top the list.
*/
;

-- @cart_items [Top 10 products actually added to carts, filtered by non-null quantity]
-- bar { x: "product", y: "adds", sort: "none", labels: "adds" }
WITH added AS (
  SELECT UNNEST(list_filter(items, lambda x: x.quantity IS NOT NULL)) AS item
  FROM google.ga4_obfuscated_sample_ecommerce.events_20210131
  WHERE event_name = 'add_to_cart'
)
SELECT CASE item.item_name
         WHEN 'Google Laptop and Cell Phone Stickers' THEN 'Laptop & Phone Stickers'
         WHEN 'YouTube Twill Sandwich Cap Black' THEN 'YT Twill Cap Black'
         WHEN 'Google Crewneck Sweatshirt Green' THEN 'Crewneck Sweatshirt Green'
         ELSE replace(item.item_name, 'Google ', '')
       END AS product,
       count(*) AS adds,
       sum(item.quantity) AS units,
       round(avg(item.price), 2) AS "price $"
FROM added
GROUP BY item.item_name
ORDER BY adds DESC, units DESC
LIMIT 10;

/* md
## 6. Most-viewed pages and traffic sources

The homepage (`/` with 2,781 views and `/store.html` with 543) dominates browsing, followed by the `Apparel` catalog (1,080), the `YouTube` brand aisle (466), and `Shopping Cart` (412). `Log In` drew 246 views from 156 visitors, and `Search Results` drew 207 views.
*/
;

-- @top_pages [Top 10 pages by page views, January 31, 2021]
-- bar { x: "page", y: "views", sort: "none", labels: "views" }
SELECT CASE
         WHEN path = '/' THEN 'Home (/)'
         WHEN path = '/store.html' THEN 'Home (/store.html)'
         WHEN path = '/basket.html' THEN 'Shopping Cart'
         WHEN path = '/signin.html' THEN 'Log In'
         WHEN path = '/asearch.html' THEN 'Search Results'
         ELSE regexp_replace(split_part(path, '/', -1), '\+', ' ', 'g')
       END AS page,
       count(*) AS views,
       count(DISTINCT user_pseudo_id) AS visitors
FROM (
  SELECT user_pseudo_id,
         regexp_replace(event_params['page_location'].string_value, '^https?://[^/]+', '')
           AS path
  FROM google.ga4_obfuscated_sample_ecommerce.events_20210131
  WHERE event_name = 'page_view'
)
GROUP BY page
ORDER BY views DESC
LIMIT 10;

/* md
Traffic attribution shows Google's obfuscation clearly: `<Other>` and `(data deleted)` account for over 800 visitors and six buyers, and `shop.googlemerchandisestore.com` appears as a self-referral. Among named channels, **`(direct)` brought the most buyers (7, 1.12% conversion)**, `google / organic` brought the most visitors (896, 4 buyers), and **`google / cpc` brought 154 visitors, 1 cart add, and zero buyers**. Scroll rates hover near half of visitors across every major channel.
*/
;

-- @sources [Traffic sources: visitors, scroll rate, cart adds, and conversion]
SELECT traffic_source.source AS source,
       traffic_source.medium AS medium,
       count(DISTINCT user_pseudo_id) AS visitors,
       round(100.0 * count(DISTINCT user_pseudo_id) FILTER (event_name = 'scroll')
         / count(DISTINCT user_pseudo_id), 1) AS "scrolled %",
       count(DISTINCT user_pseudo_id) FILTER (event_name = 'add_to_cart') AS carted,
       count(DISTINCT user_pseudo_id) FILTER (event_name = 'purchase') AS buyers,
       round(100.0 * count(DISTINCT user_pseudo_id) FILTER (event_name = 'purchase')
         / count(DISTINCT user_pseudo_id), 2) AS "conv %"
FROM google.ga4_obfuscated_sample_ecommerce.events_20210131
GROUP BY ALL
ORDER BY visitors DESC
LIMIT 10;

/* md
## 7. Phones, desktops, and the world map

Desktop brings **1,462 visitors (57.4%)**, mobile **1,019 (40.0%)**, and tablet **66 (2.6%)**. Across countries, the **United States leads with 1,103 visitors** (5 buyers), followed by India (245, 2 buyers) and Canada (180, 1 buyer). Visitors from **Singapore (15.5 events per visitor), Japan (13.7, 3 buyers from 41 visitors), Netherlands (13.3), and Italy (13.2)** browsed much more deeply than the US average of 10.3.
*/
;

-- @devices [Share of visitors by device category, January 31, 2021]
-- donut { x: "device", y: "visitors" }
SELECT device.category AS device, count(DISTINCT user_pseudo_id) AS visitors
FROM google.ga4_obfuscated_sample_ecommerce.events_20210131
GROUP BY ALL
ORDER BY visitors DESC;

-- @countries [Top 20 countries: visitors vs average events per visitor]
-- scatter { x: "visitors", y: "events per visitor", color: "bought" }
SELECT geo.country AS country,
       count(DISTINCT user_pseudo_id) AS visitors,
       round(1.0 * count(*) / count(DISTINCT user_pseudo_id), 1) AS "events per visitor",
       count(DISTINCT user_pseudo_id) FILTER (event_name = 'purchase') AS buyers,
       if(count(*) FILTER (event_name = 'purchase') > 0, 'Had buyers', 'No buyers') AS bought
FROM google.ga4_obfuscated_sample_ecommerce.events_20210131
WHERE geo.country <> '' AND geo.country IS NOT NULL
GROUP BY geo.country
ORDER BY visitors DESC
LIMIT 20;

/* md
## 8. Engagement depth by device

Pick a device category to inspect how long engaged sessions stay active on the store (capped at 600 seconds so the bulk of sessions stays readable). Most sessions are brief spikes under 30 seconds, with a long tail of deeper shoppers.
*/
;

/* input
name: device
label: Device category
type: dropdown
options: [desktop, mobile, tablet]
default: desktop
*/
;

-- @device_engagement [Distribution of active engagement time (seconds) for selected device]
-- histogram { x: "seconds", bins: 30, xLabel: "Active engagement (seconds)" }
WITH sess AS (
  SELECT user_pseudo_id,
         event_params['ga_session_id'].int_value AS sid,
         round(sum(event_params['engagement_time_msec'].int_value) / 1000.0, 1) AS seconds
  FROM google.ga4_obfuscated_sample_ecommerce.events_20210131
  WHERE device.category = {{device}}
  GROUP BY user_pseudo_id, sid
)
SELECT seconds
FROM sess
WHERE seconds > 0 AND seconds <= 600;

/* md
**Try next:** switch the device dropdown to `mobile` or `tablet`, or replace `21818790.8215652903` in `@one_journey` with `1617434.1535145542` (a repeat buyer in Singapore) to inspect a two-purchase session.

Data: Google Analytics 4 obfuscated sample export for the Google Merchandise Store (`events_20210131`), published as a public Iceberg table in `google.ga4_obfuscated_sample_ecommerce`.
*/
;
