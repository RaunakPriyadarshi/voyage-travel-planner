
import os
import json
import hashlib
import datetime as dt

import streamlit as st

# Page configuration must come before other Streamlit commands.
st.set_page_config(
    page_title="VOYAGE AI | Intelligent Travel Planner",
    page_icon="🌍",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Hosted secrets -> environment, before config/store read them.
try:
    for key, value in st.secrets.items():
        if isinstance(value, str):
            os.environ.setdefault(key, value)
except (FileNotFoundError, AttributeError):
    pass

import config
import store
import export
import trip_dates

S = st.session_state

# ---------------- Design ----------------
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;700;800&family=Playfair+Display:wght@600&display=swap');
.stApp {background:#F4F1EB; color:#101C2C}
.stApp p,.stApp label,.stApp input,.stApp textarea,.stApp h2,.stApp h3 {font-family:'DM Sans',sans-serif}
h1,h2,h3 {color:#101C2C}
[data-testid="stHeader"] {background:#F4F1EB}
.block-container {max-width:1240px; padding-top:3.5rem; padding-bottom:4rem}
[data-testid="stSidebar"] {background:#101C2C}
[data-testid="stSidebar"] * {color:#F4F1EB !important}
[data-testid="stSidebar"] .stButton button {background:transparent; border:1px solid #D9A96C}
.stTextInput input,.stNumberInput input,.stDateInput input,.stTextArea textarea {background:#fff; color:#101C2C}
.stButton button,.stDownloadButton button,.stFormSubmitButton button {min-height:46px; border-radius:12px; font-weight:700}
.stButton button[kind="primary"],.stFormSubmitButton button[kind^="primary"] {background:#101C2C; border:1px solid #101C2C; color:#fff}
.stButton button[kind="primary"]:hover,.stFormSubmitButton button[kind^="primary"]:hover {background:#163D50; border-color:#D9A96C; color:#fff}
.stFormSubmitButton button[kind^="primary"] p {color:#fff}
[data-testid="stForm"],[data-testid="stMetric"] {background:#fff; border:1px solid #E5E1D9; border-radius:16px; padding:20px; box-shadow:0 10px 28px rgba(16,28,44,.07)}
.stTabs [data-baseweb="tab-list"] {gap:22px}
.stTabs [aria-selected="true"] p {color:#8A5F2D}
.stTabs [data-baseweb="tab-highlight"] {background:#D9A96C}
.brand {font-size:21px; font-weight:800; letter-spacing:1.5px; margin-bottom:18px}
.brand span {color:#A77B43}
.hero {min-height:390px; border-radius:24px; padding:clamp(24px,4vw,52px); display:flex; flex-direction:column; justify-content:flex-end;
  background:linear-gradient(20deg,rgba(8,19,33,.95) 15%,rgba(8,19,33,.25)),url("https://images.unsplash.com/photo-1500530855697-b586d89ba3ee?w=1800&q=85") center/cover}
.hero h1 {color:#fff; font-family:'Playfair Display',serif; font-size:clamp(32px,4vw,54px); line-height:1.15; max-width:680px}
.hero p {color:#F0F2F5; font-size:16px; line-height:1.7; max-width:560px; margin:0}
.card {height:220px; border-radius:16px; margin-bottom:8px; padding:18px; display:flex; flex-direction:column; justify-content:flex-end; background-size:cover; background-position:center; color:#fff}
.card b {font-size:22px}
@media (max-width:768px) {.hero {min-height:260px} .block-container {padding-left:1rem; padding-right:1rem}}
</style>
""", unsafe_allow_html=True)


# ---------------- Helpers ----------------
def brand():
    st.markdown(
        '<div class="brand">✈ VOYAGE <span>AI</span></div>',
        unsafe_allow_html=True,
    )


def hero(title, description):
    st.markdown(
        f'<div class="hero"><h1>{title}</h1><p>{description}</p></div>',
        unsafe_allow_html=True,
    )


def heading(title, description):
    st.subheader(title)
    st.caption(description)


def destination_cards():
    places = [
        ("Paris", "Romance and architecture", "1502602898657-3e91760cbb34"),
        ("Bali", "Tropical escape", "1537996194471-e657df975ab4"),
        ("Tokyo", "Culture and city life", "1540959733332-eab4deabeeaf"),
        ("Switzerland", "Mountains and nature", "1531366936337-7c912a4589a7"),
    ]

    for col, (name, caption, photo) in zip(st.columns(4), places):
        with col:
            url = f"https://images.unsplash.com/photo-{photo}?w=800&q=85"

            st.markdown(
                f'<div class="card" style="background-image:linear-gradient(0deg,rgba(7,17,29,.85),transparent 70%),url({url})">'
                f"<b>{name}</b>{caption}</div>",
                unsafe_allow_html=True,
            )

            st.button(
                f"Plan {name}",
                key=f"plan_{name}",
                use_container_width=True,
                on_click=S.update,
                kwargs={"dest_input": name},
            )


def fail(message, exc):
    print(f"{message}: {exc!r}")
    st.error(f"{message}. Please try again.")


def itinerary_markdown(row):
    plan = row["plan"]
    out = [f"# {row['title']}"]

    for day in plan["days"]:
        out.append(
            f"## {day['date']} · {day['destination']}"
        )

        out.extend(
            f"- {a.get('time', '')} {a.get('name', '')} "
            f"({a.get('hours', 0)}h) {a.get('notes', '')}"
            for a in day.get("activities", [])
        )

        out.extend(
            f"{k.title()}: {day[k]}"
            for k in ("transport", "food", "stay", "notes")
            if day.get(k)
        )

        out.append(
            f"Estimated day cost: {plan.get('currency', '')} "
            f"{float(day.get('cost', 0) or 0):,.0f}"
        )

    out.append("All prices are AI estimates, not quotes or bookings.")

    return "\n\n".join(out)


def shared_itinerary_markdown(shared_trip):
    """Build a read-only itinerary from the restricted public RPC response."""

    title = shared_trip.get("title")

    if not isinstance(title, str) or not title.strip():
        title = "Shared travel itinerary"

    plan = shared_trip.get("plan")

    if not isinstance(plan, dict):
        raise ValueError("The shared itinerary has an invalid format.")

    days = plan.get("days")

    if not isinstance(days, list):
        raise ValueError("The shared itinerary does not contain valid days.")

    currency = plan.get("currency", "")
    out = [f"# {title}"]

    if not days:
        out.append("No itinerary days are currently available.")

    for index, day in enumerate(days, start=1):
        if not isinstance(day, dict):
            continue

        date = day.get("date", "")
        destination = day.get("destination", "Destination")

        out.append(f"## Day {index} · {date} · {destination}")

        activities = day.get("activities", [])

        if isinstance(activities, list):
            for activity in activities:
                if not isinstance(activity, dict):
                    continue

                time = activity.get("time", "")
                name = activity.get("name", "Activity")
                hours = activity.get("hours", "")
                notes = activity.get("notes", "")

                line = f"- {time} {name}".strip()

                if hours not in (None, ""):
                    line += f" ({hours}h)"

                if notes:
                    line += f" — {notes}"

                out.append(line)

        for key in ("transport", "food", "stay", "notes"):
            value = day.get(key)

            if value:
                out.append(f"{key.title()}: {value}")

        cost = day.get("cost")

        if cost is not None:
            out.append(
                f"Estimated day cost: {currency} {cost}"
            )

    out.append(
        "All prices are AI estimates, not quotes or bookings."
    )

    return "\n\n".join(out)


def use_quota():
    try:
        if store.use_quota(S.sb):
            return True

        st.warning(
            "Daily AI limit reached. Try again tomorrow."
        )

    except Exception as exc:
        fail("Could not check your daily limit", exc)

    return False


def show_budget(row):
    import planner

    plan, trip = row["plan"], row["trip"]

    travelers = int(trip["travelers"])
    limit = float(trip["budget"])

    currency = plan.get(
        "currency",
        trip.get("currency", "INR"),
    )

    info = planner.budget_insights(
        plan,
        travelers,
        limit,
    )

    totals = info["totals"]

    symbol = {
        "INR": "₹",
        "USD": "$",
        "EUR": "€",
        "GBP": "£",
    }.get(currency, currency + " ")

    def money(amount):
        return f"{symbol}{float(amount):,.2f}"

    st.subheader("Budget overview")

    show, text = {
        "over_budget": (
            st.error,
            "Your estimated expenses exceed the trip budget.",
        ),
        "near_limit": (
            st.warning,
            "Your estimated expenses are close to the budget limit.",
        ),
        "within_budget": (
            st.success,
            "Your estimated expenses are currently within budget.",
        ),
    }.get(
        info["budget_status"],
        (st.info, "Add budget estimates to see your budget status."),
    )

    show(text)

    used = info["budget_utilization_percent"]

    if used is not None:
        st.progress(
            min(max(used / 100, 0.0), 1.0),
            text=f"{used:.1f}% of your budget used (estimate)",
        )

    c1, c2, c3, c4 = st.columns(4)

    left = totals["remaining"]

    c1.metric("Estimated total", money(totals["total"]))
    c2.metric("Per person", money(totals["per_person"]))
    c3.metric("Per day", money(totals["per_day"]))
    c4.metric("Budget left", money(left))

    st.caption(
        "Amounts are for the whole group unless marked per person."
    )

    breakdown, daily, tips = st.tabs(
        ["Breakdown", "Daily spending", "Checks and savings"]
    )

    with breakdown:
        st.dataframe(
            [
                {
                    "Category": k.replace("_", " ").title(),
                    "Estimated amount": money(v),
                    "Share": f"{info['category_shares'][k]:.1f}%",
                }
                for k, v in totals["by_category"].items()
            ],
            use_container_width=True,
            hide_index=True,
        )

    with daily:
        d1, d2 = st.columns(2)

        d1.metric(
            "Estimated daily spending",
            money(info["daily_cost_total"]),
        )

        d2.metric(
            "Average daily cost",
            money(info["average_daily_cost"]),
        )

        if info["daily_breakdown"]:
            st.dataframe(
                [
                    {
                        "Day": d["day"],
                        "Date": d["date"] or "Not specified",
                        "Destination": d["destination"],
                        "Estimated cost": money(d["cost"]),
                    }
                    for d in info["daily_breakdown"]
                ],
                use_container_width=True,
                hide_index=True,
            )

        for d in info["expensive_days"]:
            st.warning(
                f"Day {d['day']}, {d['destination']}: "
                f"{money(d['cost'])}. "
                f"The daily average is {money(d['average_daily_cost'])}."
            )

    with tips:
        for warning in [
            *info["data_warnings"],
            *planner.checks(plan, travelers, limit),
        ]:
            st.warning(warning)

        for suggestion in info["suggestions"]:
            st.info(suggestion)

        if not info["suggestions"]:
            st.caption(
                "More budget information is needed for savings suggestions."
            )

    st.caption(
        "AI estimates, not guaranteed prices. Verify before booking."
    )


# ---------------- Supabase connection ----------------
if "sb" not in S:
    try:
        S.sb = store.client()

    except Exception as exc:
        st.error(
            "Could not connect to Supabase. "
            "Check SUPABASE_URL and SUPABASE_ANON_KEY."
        )
        print(f"Supabase client initialization failed: {exc!r}")
        st.stop()


# ---------------- Public shared-trip view ----------------
def show_shared_trip(sb, token):
    """Display a publicly shared trip without requiring authentication."""

    brand()

    heading(
        "Shared travel itinerary",
        "Someone has shared their travel plan with you.",
    )

    try:
        shared_trip = store.shared(sb, token)

        if shared_trip is None:
            st.warning(
                "This sharing link is invalid, expired, or has been disabled."
            )

        else:
            markdown = shared_itinerary_markdown(shared_trip)

            with st.container(border=True):
                st.markdown(markdown)

            st.caption(
                "You are viewing a read-only shared itinerary. "
                "Prices and activities are AI-generated estimates."
            )

            st.download_button(
                "Download itinerary",
                data=markdown,
                file_name="shared_trip.md",
                mime="text/markdown",
                use_container_width=True,
            )

    except Exception as exc:
        print(f"Public shared-trip retrieval failed: {exc!r}")

        st.error(
            "Could not load this shared itinerary. "
            "Please try again later."
        )

    st.divider()

    if st.button(
        "Back to VOYAGE AI",
        use_container_width=True,
    ):
        if "share" in st.query_params:
            del st.query_params["share"]

        st.rerun()


# A valid sharing link is accessible before login.
# This route only calls the restricted get_shared_trip RPC.
share_token = st.query_params.get("share")

if share_token:
    show_shared_trip(S.sb, share_token)
    st.stop()


# ---------------- Authentication ----------------
if "user" not in S:
    S.user = None


def set_user(auth_user):
    if auth_user is None or not getattr(auth_user, "id", None):
        return False

    S.user = {
        "id": auth_user.id,
        "email": getattr(auth_user, "email", "") or "",
    }

    return True


if S.user is None:
    brand()

    left, right = st.columns([1.25, 1], gap="large")

    with left:
        hero(
            "Every great journey starts with a plan.",
            "Get a day-by-day itinerary, keep an eye on your budget "
            "and save all your trips in one place.",
        )

    with right:
        st.subheader("Welcome, traveller")

        login_tab, signup_tab, reset_tab = st.tabs(
            ["Sign in", "Create account", "Reset password"]
        )

        with login_tab:
            with st.form("voyage_login_form"):
                email = st.text_input(
                    "Email address",
                    placeholder="you@example.com",
                )

                password = st.text_input(
                    "Password",
                    type="password",
                )

                submitted = st.form_submit_button(
                    "Sign in",
                    type="primary",
                    use_container_width=True,
                )

            if submitted:
                if not email.strip() or not password:
                    st.warning(
                        "Enter both your email and password."
                    )

                else:
                    try:
                        with st.spinner("Signing you in..."):
                            response = S.sb.auth.sign_in_with_password(
                                {
                                    "email": email.strip(),
                                    "password": password,
                                }
                            )

                        if set_user(response.user):
                            st.rerun()

                        st.error(
                            "Supabase did not return a valid user."
                        )

                    except Exception as exc:
                        print(
                            f"Supabase sign-in failed: {exc!r}"
                        )

                        st.error(
                            "Could not sign in. Check your email and password, "
                            "and confirm your email if you haven't yet."
                        )

        with signup_tab:
            with st.form("voyage_signup_form"):
                new_email = st.text_input(
                    "Email address",
                    placeholder="you@example.com",
                )

                new_password = st.text_input(
                    "Create password",
                    type="password",
                    help="At least 8 characters",
                )

                confirm = st.text_input(
                    "Confirm password",
                    type="password",
                )

                signup = st.form_submit_button(
                    "Create account",
                    type="primary",
                    use_container_width=True,
                )

            if signup:
                if not new_email.strip():
                    st.warning("Enter your email address.")

                elif len(new_password) < 8:
                    st.warning(
                        "Your password must contain at least 8 characters."
                    )

                elif new_password != confirm:
                    st.warning("The passwords do not match.")

                else:
                    try:
                        with st.spinner("Creating your account..."):
                            response = S.sb.auth.sign_up(
                                {
                                    "email": new_email.strip(),
                                    "password": new_password,
                                }
                            )

                        if response.session and set_user(response.user):
                            st.rerun()

                        else:
                            st.success(
                                "Check your email for the confirmation link, "
                                "then sign in."
                            )

                    except Exception as exc:
                        print(
                            f"Supabase sign-up failed: {exc!r}"
                        )

                        st.error(
                            "Account creation failed. The email may already "
                            "be registered, or the password may not meet "
                            "the requirements."
                        )

        with reset_tab:
            with st.form("voyage_reset_form"):
                reset_email = st.text_input(
                    "Registered email address",
                    placeholder="you@example.com",
                )

                reset = st.form_submit_button(
                    "Send reset link",
                    use_container_width=True,
                )

            if reset:
                if not reset_email.strip():
                    st.warning(
                        "Enter your registered email address."
                    )

                else:
                    try:
                        S.sb.auth.reset_password_email(
                            reset_email.strip()
                        )

                        st.success(
                            "If the account exists, a reset email will be sent."
                        )

                    except Exception as exc:
                        print(
                            f"Password reset request failed: {exc!r}"
                        )

                        st.error(
                            "Could not submit the reset request. "
                            "Please try again."
                        )

    st.stop()


# ---------------- Signed-in app ----------------
sb, user = S.sb, S.user

st.sidebar.markdown("## VOYAGE AI")
st.sidebar.caption("Travel beyond ordinary")

page = st.sidebar.radio(
    "Your workspace",
    ["New trip", "My trips"],
)

st.sidebar.markdown("---")
st.sidebar.caption("Signed in as")
st.sidebar.write(user["email"])

if st.sidebar.button(
    "Log out",
    use_container_width=True,
):
    try:
        sb.auth.sign_out()

    except Exception as exc:
        print(f"Supabase sign-out failed: {exc!r}")

    finally:
        S.clear()

    st.rerun()


brand()


# ---------------- New trip ----------------
if page == "New trip":
    hero(
        "Your next adventure begins here.",
        "Tell us where you want to go and get activities, stays, "
        "transport ideas and a budget.",
    )

    heading(
        "Need inspiration?",
        "Pick a destination or type your own below.",
    )

    destination_cards()

    heading(
        "Plan your trip",
        "You can review the itinerary before saving it.",
    )

    with st.container(border=True):
        a, b = st.columns(2, gap="large")

        origin = a.text_input(
            "Starting from",
            placeholder="e.g. New Delhi, India",
        )

        dest = b.text_input(
            "Destinations (comma separated)",
            key="dest_input",
            placeholder="e.g. Paris, Rome, Switzerland",
        )

        today = dt.date.today()

        start = a.date_input(
            "Departure",
            today + dt.timedelta(days=14),
            min_value=today,
        )

        # The picker itself blocks dates before departure or past the limit.
        earliest, latest, selected = trip_dates.return_window(
            start, S.get("return_date")
        )

        end = b.date_input(
            "Return",
            selected,
            min_value=earliest,
            max_value=latest,
        )
        S.return_date = end

        travelers = a.number_input(
            "Travellers",
            min_value=1,
            max_value=20,
            value=2,
            step=1,
        )

        currency = b.selectbox(
            "Currency",
            ["INR", "USD", "EUR", "GBP"],
        )

        inr = currency == "INR"

        budget = a.number_input(
            "Total budget",
            min_value=1000 if inr else 50,
            value=50000 if inr else 1500,
            step=1000 if inr else 50,
        )

        stay = b.selectbox(
            "Accommodation",
            [
                "Mid-range hotel",
                "Budget",
                "Hostel",
                "Homestay",
                "Luxury",
            ],
        )

        interests = st.multiselect(
            "Interests",
            [
                "Adventure",
                "Nature",
                "Beaches",
                "History",
                "Food",
                "Culture",
                "Relaxation",
            ],
            placeholder="Choose what you enjoy...",
        )

        extra = st.text_area(
            "Other preferences",
            max_chars=500,
            placeholder="Special requests or places you'd love to visit...",
        )

        if st.button(
            "Generate my travel plan",
            type="primary",
            use_container_width=True,
        ):
            if not origin.strip() or not dest.strip():
                st.warning(
                    "Enter a starting place and a destination."
                )

            elif not 0 <= (end - start).days < 14:
                st.warning(
                    "Return must be on or after departure, within 14 days."
                )

            elif use_quota():
                trip = {
                    "origin": origin.strip(),
                    "destination": dest.strip(),
                    "start": str(start),
                    "end": str(end),
                    "travelers": int(travelers),
                    "currency": currency,
                    "budget": float(budget),
                    "stay": stay,
                    "interests": interests,
                    "other": extra,
                }

                try:
                    import planner

                    with st.spinner(
                        "Researching your journey. This may take a few minutes..."
                    ):
                        out, cfg = planner.start(
                            f"Plan a trip with these details: {trip}"
                        )

                    if "__interrupt__" in out:
                        S.draft = {
                            "text": out.get(
                                "itinerary",
                                "Review the proposed itinerary below.",
                            ),
                            "cfg": cfg,
                            "trip": trip,
                            "revision": 0,
                            "approved": False,
                            "plan": None,
                        }

                    else:
                        st.warning(
                            out.get(
                                "final_response",
                                "No plan was produced.",
                            )
                        )

                except Exception as exc:
                    fail("Planning failed", exc)


    # ---------------- Human review, then save ----------------
    if "saved_message" in S:
        st.success(S.pop("saved_message"))
        st.balloons()

    if "draft" in S:
        draft = S.draft

        heading(
            "Review your itinerary",
            "Nothing is saved until you approve it.",
        )

        with st.container(border=True):
            st.markdown(draft["text"])

        feedback = ""

        if not draft["approved"]:
            feedback = st.text_area(
                "Changes you want",
                max_chars=1500,
                placeholder="e.g. Add more nature activities",
                key=f"feedback_{draft['revision']}",
            ).strip()

        c1, c2, c3 = st.columns(3)

        revise_clicked = not draft["approved"] and c1.button(
            "Request changes",
            use_container_width=True,
        )
        approve_clicked = c2.button(
            "Retry saving" if draft["approved"] else "Approve and save",
            type="primary",
            use_container_width=True,
        )
        discard_clicked = c3.button(
            "Discard draft",
            use_container_width=True,
        )

        if discard_clicked:
            S.pop("draft")
            st.rerun()

        elif revise_clicked:
            if not feedback:
                st.warning("Describe the changes you want first.")

            elif use_quota():
                try:
                    import planner

                    with st.spinner("Revising your itinerary..."):
                        draft["text"] = planner.revise(draft["cfg"], feedback)

                    draft["revision"] += 1
                    st.rerun()

                except Exception as exc:
                    fail("Could not apply your changes", exc)

        elif approve_clicked:
            if feedback:
                st.warning(
                    "You typed changes but haven't sent them. Click "
                    "Request changes, or clear the box to approve as is."
                )

            else:
                draft["approved"] = True

                try:
                    import planner

                    with st.spinner("Building your day-by-day plan..."):
                        # Kept so that a failed save does not redo the AI work.
                        if draft["plan"] is None:
                            draft["plan"] = planner.finish(
                                draft["cfg"],
                                draft["trip"],
                            )

                        store.save(
                            sb,
                            user["id"],
                            {
                                "title": (
                                    f"{draft['trip']['destination']} · "
                                    f"{draft['trip']['start']}"
                                ),
                                "trip": draft["trip"],
                                "plan": draft["plan"],
                            },
                        )

                    S.pop("draft")
                    S.saved_message = (
                        "Your trip has been saved. Open it under My trips."
                    )
                    st.rerun()

                except Exception as exc:
                    fail(
                        "Could not save the trip. Your draft is still here; "
                        "click the save button again",
                        exc,
                    )


# ---------------- My trips ----------------
else:
    heading(
        "My trips",
        "Select a saved trip to view and edit it.",
    )

    try:
        trips = store.list_trips(sb)

    except Exception as exc:
        fail("Could not load trips", exc)
        st.stop()

    if not trips:
        st.info(
            "No saved trips yet. Start by creating a new trip."
        )
        st.stop()

    by_id = {
        t["id"]: t
        for t in trips
    }

    selected_id = st.selectbox(
        "Choose a trip",
        list(by_id),
        format_func=lambda i: by_id[i]["title"],
    )

    row = by_id[selected_id]

    plan = row["plan"]

    show_budget(row)

    heading(
        "Customise your journey",
        "Choose a day to edit.",
    )

    if not plan.get("days"):
        st.warning(
            "This saved trip does not contain any itinerary days."
        )
        st.stop()

    n = st.selectbox(
        "Select day",
        range(len(plan["days"])),
        format_func=lambda i: (
            f"Day {i + 1} · {plan['days'][i].get('date', '')}"
        ),
    )

    day = plan["days"][n]

    # New content gets new widgets, so old values can't overwrite it.
    version = hashlib.md5(
        json.dumps(day, sort_keys=True, default=str).encode()
    ).hexdigest()[:8]
    prefix = f"{row['id']}_{n}_{version}"

    with st.container(border=True):
        st.markdown(
            f"### Day {n + 1} · "
            f"{day.get('destination', 'Destination')}"
        )

        for key in ("transport", "food", "stay", "notes"):
            day[key] = st.text_input(
                key.title(),
                day.get(key, ""),
                key=f"{prefix}_{key}",
            )

        day["cost"] = st.number_input(
            "Day cost estimate",
            min_value=0.0,
            value=float(day.get("cost", 0) or 0),
            key=f"{prefix}_cost",
        )

        st.markdown("#### Activities")

        activities = st.data_editor(
            day.get("activities", []),
            num_rows="dynamic",
            key=f"{prefix}_activities",
            width="stretch",
        )

    points = [
        {
            "lat": a["lat"],
            "lon": a["lon"],
        }
        for a in day.get("activities", [])
        if a.get("lat") is not None
        and a.get("lon") is not None
    ]

    if points:
        st.map(points)

        st.caption(
            "Pin locations are approximate (AI-generated)."
        )

    wish = st.text_input(
        "What should a new version of this day focus on?",
        placeholder="e.g. More sightseeing, less travel time",
    )

    col_save, col_regen, col_share, col_delete = st.columns(4)

    try:
        import planner

        if col_save.button(
            "Save edits",
            type="primary",
            use_container_width=True,
        ):
            plan["days"][n] = (
                planner.Day.model_validate(
                    {
                        **day,
                        "activities": planner.clean_activities(activities),
                    }
                ).model_dump()
            )

            store.save(
                sb,
                user["id"],
                row,
            )

            st.success("Changes saved.")

        if col_regen.button(
            "Regenerate day",
            use_container_width=True,
        ):
            if not use_quota():
                st.stop()

            with st.spinner("Rewriting this day..."):
                plan["days"][n] = planner.regenerate_day(
                    plan,
                    n,
                    wish,
                    row["trip"],
                )

            store.save(
                sb,
                user["id"],
                row,
            )

            st.rerun()

        if col_share.button(
            "Share link",
            width="stretch",
        ):
            token = store.share(
                sb,
                row["id"],
                True,
            )

            app_url = os.getenv(
                "APP_URL",
                "http://localhost:8501",
            ).strip().rstrip("/")
            st.success("Sharing link created.")

            st.code(
                f"{app_url}/?share={token}"
            )

        if col_share.button(
            "Stop sharing",
            use_container_width=True,
        ):
            store.share(
                sb,
                row["id"],
                False,
            )

            st.success("Sharing disabled.")

        sure = col_delete.checkbox(
            "Confirm delete",
            key=f"confirm_delete_{row['id']}",
        )

        if col_delete.button(
            "Delete trip",
            disabled=not sure,
            use_container_width=True,
        ):
            store.delete(
                sb,
                row["id"],
            )

            st.rerun()

    except Exception as exc:
        fail("That action failed", exc)


    # ---------------- Exports ----------------
    heading(
        "Take it with you",
        "Download your plan or add it to your calendar.",
    )

    x, y, z = st.columns(3)

    text = itinerary_markdown(row)

    x.download_button(
        "Download text",
        text,
        "trip.md",
        use_container_width=True,
    )

    try:
        y.download_button(
            "Download PDF",
            export.pdf(text),
            "trip.pdf",
            "application/pdf",
            use_container_width=True,
        )
    except Exception as exc:
        print(f"PDF export failed: {exc!r}")
        y.error("PDF export failed. Use Download text instead.")

    z.download_button(
        "Add to calendar",
        export.ics(row),
        "trip.ics",
        "text/calendar",
        use_container_width=True,
    )


st.divider()

st.caption(
    "VOYAGE AI. Discover more, plan smarter, travel further."
)
