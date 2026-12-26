# AI Travel Planner: setup

## 1. Get keys
| Variable | Where | Needed? |
|---|---|---|
| GROQ_API_KEY | console.groq.com | Yes |
| SUPABASE_URL, SUPABASE_ANON_KEY | supabase.com > your project > Settings > API (anon / publishable key, never service_role) | Yes |
| TAVILY_API_KEY | tavily.com | Optional (hotel search) |
| AVIATION_STACK_API_KEY | aviationstack.com | Optional (airport/airline data) |
| OPENWEATHER_API_KEY | openweathermap.org | Optional (weather) |

## 2. Set up Supabase (once)
1. Create a project.
2. SQL Editor > paste all of `supabase_schema.sql` > Run.
3. Run `supabase_limits.sql` the same way.
4. For password reset, edit the "Reset password" email template to include `{{ .Token }}`.
5. Authentication > enable the Email provider. With "Confirm email" on, users must click the emailed link before logging in; set Site URL to your app's address.

## 3. Run (Python 3.10+)
    python -m venv .venv
    .venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
    pip install -r requirements-dev.txt
    copy .env.example .env          # macOS/Linux: cp; then paste your keys
    python -m pytest tests
    streamlit run app.py

Leave DATABASE_URL blank. Trips are saved through Supabase. (If you set it, the agent checkpoint tables are created in your database without Row Level Security, which exposes them through Supabase's API unless you enable it on them.)

## 4. Check it works
Register, generate a short trip, review and save it, then in My trips: edit, regenerate a day, share, delete. Register a second account and confirm it sees no trips.

## 5. Deploy (Streamlit Community Cloud)
Push to GitHub (never commit .env), create an app with `app.py` as the main file, and add the same variables as top-level secrets. Set APP_URL and the Supabase Site URL to the public address.

## Human approval
The AI pauses after drafting. Choose **Request changes** (the draft is revised and shown again, as often as needed), **Approve and save**, or **Discard draft**. Nothing is saved without approval.

## Limits
- Prices, budgets and map pins are AI estimates. There is no live fare, hotel availability or booking.
- A draft not yet saved is lost if the page reloads.
- Each account gets 20 AI actions per day (change the number in supabase_limits.sql). Many sign-ups can still add cost, so set a spending limit with your AI provider.
- Weather covers only the first destination and the next 5 days.
- Not included: payments, group editing, live booking.

## Docker
    docker build -t travel-planner .
    docker run --env-file .env -p 8501:8501 travel-planner
Use one instance (or sticky sessions). PDF export uses DejaVu Sans; scripts it lacks (e.g. Devanagari, CJK) may not render. If no font is found, non-Latin text shows as "?".
