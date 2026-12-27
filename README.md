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

### Administrator accounts

The administrator portal uses Supabase email/password authentication. Only addresses listed in the comma-separated `ADMIN_EMAILS` environment variable can register or sign in as admins; it defaults to `yanamalaphanindrareddy@gmail.com`. Keep this list limited to trusted administrators. Set a stable, private `FLASK_SECRET_KEY` and set `COOKIE_SECURE=true` when deployed over HTTPS. The administrator portal is available at `/admin_dashboard` (the older `/bus` URL remains available after login).

### Supabase setup

Bus records and live bus updates are stored in Supabase. Create a Supabase project, run [`supabase/schema.sql`](supabase/schema.sql) in its SQL Editor, then configure these server-side environment variables:

* `SUPABASE_URL` – the project URL.
* `SUPABASE_SERVICE_ROLE_KEY` – the project service-role key. Keep it private; never add it to browser code or commit it.
* `SUPABASE_ANON_KEY` – the project's anon or publishable API key, used by Flask for passenger and administrator authentication.
* `OPENWEATHER_API_KEY` – OpenWeather key used by the driver dashboard.

Set the required values in your local environment and in the Render service's environment settings. The service-role key is used only by Flask; row-level security is enabled on the database tables, and the browser accesses bus data through Flask's API. The driver dashboard uses the OpenWeather key for weather information. Passenger, administrator, and driver place searches use OpenStreetMap Nominatim (with Open-Meteo as a search fallback where supported), and driving routes use OSRM through Flask; maps do not require an OpenRouteService key. Run or rerun [`supabase/schema.sql`](supabase/schema.sql) when setting up or updating the database. It creates the additive departure-schedule and booking tables and the atomic seat-reservation function alongside the existing bus fields. Existing bus and route records are not changed. The new database starts empty; add buses through the administrator portal after configuring Supabase. Driver passwords are stored as hashes.

### Passenger accounts

The `/user` passenger portal requires an account. Passengers can register and sign in with email and password using Supabase Auth. Email confirmation is disabled in the Supabase Auth settings, so users can sign in without a confirmation link. Set a stable `FLASK_SECRET_KEY` in Render so sessions remain valid across app restarts.

The passenger dashboard keeps its voice assistant and live map and also supports searches by route, service number, or vehicle number using buses entered by administrators. The assistant can search by a route stop or city name (for example, Madurai) and show matching bus details, current status, seat availability, and update age. The timetable card shows matching buses and their live status. Administrators can add future departures at `/admin_schedules`; passengers can search by route and date, reserve up to six available seats per booking, and review their booking reference under “My bookings.” Reservations do not collect payment. Seat availability is enforced atomically so a seat cannot be reserved twice. Emergency call links open the passenger's phone dialer and require confirmation: 181 for women-safety assistance, 108 for ambulance help, 112 for emergency response, and 1033 for national-highway assistance. The portal does not dispatch responders or automatically share a passenger's location.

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

