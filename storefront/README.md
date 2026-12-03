# Fake store website

A one-page React (Vite) site that sends new orders to `POST /api/intake/orders`. Run it with
`npm install && npm run dev` (http://localhost:5174), with the API running on :8000
(`API_PROXY_TARGET=http://localhost:8010 npm run dev` points it at another port).

- **Customer:** one of the known customers (from `GET /api/intake/customers`, which gives the order that
  customer's segment) or a guest.
- **Deliver by:** the API's default (5 PM Eastern on the next weekday), in 2 hours, today by 5 PM, or a
  date and time of your own. The presets are in Eastern time (`src/deadlines.js`, tested with `npm test`).
- After placing, the page shows the tracking number, which customer service types into a ticket.

See the root [README](../README.md) for the whole project and [.env.example](.env.example) for optional settings.
