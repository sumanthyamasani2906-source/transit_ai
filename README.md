# AI-Smart-Bus

[Deployed Link](https://ai-smart-bus.onrender.com)

## Overview

AI-Smart-Bus is an intelligent web-based transportation system designed to enhance the public bus experience through AI-driven insights and real-time data. The platform helps in optimizing bus routes, monitoring operations, and improving overall passenger convenience.

## Features

* Real-time bus tracking and live updates.
* AI-powered route optimization and scheduling.
* Passenger and fleet analytics dashboard.
* Admin and user-friendly interfaces.
* Responsive design for mobile and desktop.

## Technologies Used

* **Python** – Backend logic.
* **Flask** – Web framework.
* **HTML, CSS, JavaScript** – Frontend development.
* **Machine Learning Libraries** – Predictive analysis.
* **Pandas, NumPy** – Data processing.
* **APIs** – Real-time bus data integration.

## Getting Started

### Prerequisites

* Python 3.x
* pip (Python package manager)

### Installation

1. Clone the repository:

   ```bash
   git clone https://github.com/giri521/Ai-Smart-Bus.git
   ```
2. Navigate to the project directory:

   ```bash
   cd Ai-Smart-Bus
   ```
3. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```
4. Run the application:

   ```bash
   python app.py
   ```
5. Open your browser and go to `http://127.0.0.1:5000/` or use the deployed link.

### Admin portal configuration

Admin pages are protected by a Flask session. Configure these environment variables before signing in:

* `ADMIN_USERNAME` – administrator login name (defaults to `admin`).
* `ADMIN_PASSWORD` – required administrator password. Admin login is disabled if this is unset.
* `FLASK_SECRET_KEY` – long random secret used to sign session cookies; keep it private and stable across restarts.
* `COOKIE_SECURE` – set to `true` when deployed over HTTPS (for example, on Render).

Set these values in the hosting provider's environment/secrets settings, not in source files. After changing them, restart the app. The administrator portal is available at `/admin_dashboard` (the older `/bus` URL remains available after login).

### Supabase setup

Bus records and live bus updates are stored in Supabase. Create a Supabase project, run [`supabase/schema.sql`](supabase/schema.sql) in its SQL Editor, then configure these server-side environment variables:

* `SUPABASE_URL` – the project URL.
* `SUPABASE_SERVICE_ROLE_KEY` – the project service-role key. Keep it private; never add it to browser code or commit it.
* `SUPABASE_ANON_KEY` – the project's anon or publishable API key, used by Flask to call Supabase Auth for passenger accounts.
* `ORS_API_KEY` – OpenRouteService key used by route and stop lookups.
* `OPENWEATHER_API_KEY` – OpenWeather key used by the driver dashboard.

Set the required values in your local environment and in the Render service's environment settings. The service-role key is used only by Flask; row-level security is enabled on the `buses` table, and the browser accesses bus data through Flask's API. Route/weather keys are injected into the pages at runtime for their browser-based API requests; restrict those keys to the required APIs and your domains. The new database starts empty; add buses through the administrator portal after configuring Supabase. Driver passwords are stored as hashes.

### Passenger accounts

The `/user` passenger portal requires an account. Passengers can register and sign in with email and password using Supabase Auth. Configure the Supabase email provider and set `SUPABASE_ANON_KEY` in Render; if email confirmation is enabled, passengers must confirm their address before signing in. Also set a stable `FLASK_SECRET_KEY` in Render so passenger sessions remain valid across app restarts.

## Usage

1. Open the application.
2. Users can view live bus data, predicted arrival times, and available routes.
3. Admins can manage routes, analyze performance, and view insights.
4. The system leverages AI for improving bus scheduling and minimizing delays.

## File Structure

```
AI-Smart-Bus/
│
├── app.py                # Main Flask application
├── templates/            # HTML files
├── static/               # CSS and JavaScript assets
├── models/               # AI/ML models (if applicable)
├── requirements.txt      # Dependencies
└── README.md             # Project documentation
```

## Future Enhancements

* Integration of IoT sensors for real-time bus condition monitoring.
* Implementation of predictive maintenance alerts.
* Enhanced passenger experience with live notifications.
* Expansion to multiple city-level deployments.
* AI-based load prediction for dynamic scheduling.

## Contributing

Contributions are welcome! Fork this repository, make your improvements, and submit a pull request. Suggested enhancements include UI upgrades, analytics improvements, and real-time tracking integrations.

