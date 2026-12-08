# GymOS – Advanced Gym Management System

Academic prototype built with Python, Flask, SQLite, Jinja templates and QR codes.

## Run locally (Windows)

```bat
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000.


## Open GymOS on another computer on the same Wi-Fi

1. Connect the host laptop and the other computer to the **same Wi-Fi/router**.
2. On the host laptop, open the project folder and double-click `START_GYMOS.bat`.
3. Keep the black terminal window open. It prints a network address similar to `http://192.168.1.5:5000`.
4. On the other computer, open Chrome and enter that exact network address.
5. If Windows asks whether Python may communicate on a private network, allow it on **Private networks**. If no prompt appears and the page cannot load, allow inbound TCP port 5000 for Python/your network in Windows Defender Firewall. Only do this on a trusted private network.
6. If the address changes after reconnecting to Wi-Fi, use the new address printed by `START_GYMOS.bat`.

**Important:** `localhost` and `127.0.0.1` work only on the computer running GymOS. The other computer must use the host laptop's printed LAN address. Both devices must remain on the same local network. This setup does **not** publish GymOS to the public internet.

The database file `gym.db` is stored in this project folder. Keep the folder in one place and make backups. Do not run two separate copies against different folders if you expect them to share the same records.

## Demo accounts

| Role | Username | Password |
|---|---|---|
| Admin | admin | admin123 |
| Receptionist | reception | reception123 |
| Trainer | trainer | trainer123 |
| Member | member | member123 |

Demo accounts are seeded when the app starts. If a username already exists, the app deliberately does not overwrite its password. If the login says "Invalid username or password", run this from the extracted project folder:

```bat
python reset_demo_accounts.py
```

Then try the exact lowercase username and password from the table. This resets only the four demo passwords and reactivates those demo accounts; it does not delete members, attendance, or payment records. Do not use these demo passwords for real personal data.

## Free online hosting: PythonAnywhere (SQLite-compatible path)

This project uses SQLite. PythonAnywhere's free account currently lists one web app, one web worker, 512 MiB disk, 100 CPU seconds, and a one-month web-app expiry. This can be useful for a short academic demo, but it is limited and not a permanent production host. Confirm current limits before relying on it.

1. Create a free account at https://www.pythonanywhere.com/.
2. Open **Consoles → Bash**.
3. Upload the extracted `gym_management_advanced` project folder using the Files page, or clone your GitHub repository in the Bash console.
4. In Bash, enter `cd ~/gym_management_advanced` (adjust if you uploaded it elsewhere).
5. Create an environment and install dependencies:

   ```bash
   python3 -m venv ~/.virtualenvs/gymos
   source ~/.virtualenvs/gymos/bin/activate
   pip install -r requirements.txt
   ```

6. Open **Web → Add a new web app**. Choose the free/manual configuration and the Python version offered by your account.
7. In the Web tab, set the virtualenv to `/home/YOUR_USERNAME/.virtualenvs/gymos`.
8. Open the WSGI configuration file shown on the Web tab. Replace its Flask example with the following, changing `YOUR_USERNAME` to your PythonAnywhere username and confirming the project folder path:

   ```python
   import sys
   project = '/home/YOUR_USERNAME/gym_management_advanced'
   if project not in sys.path:
       sys.path.insert(0, project)
   from app import app as application
   ```

9. In a Bash console, run:

   ```bash
   cd ~/gym_management_advanced
   source ~/.virtualenvs/gymos/bin/activate
   python reset_demo_accounts.py
   ```

10. Return to the Web tab and click **Reload**. Open the public `YOUR_USERNAME.pythonanywhere.com` link from any device.

The SQLite database is created in the project folder as `gym.db`. Keep the project in your account's persistent home directory; do not put it in `/tmp`. Download regular backups of `gym.db` from the Files page. Free hosting limits can change; do not use this academic demo host for sensitive real gym data.

## Render free-tier warning

The included `render.yaml` is configured for a paid Starter service with a persistent disk. Do not use that Blueprint if you require a $0 deployment. Render Free web services have an ephemeral filesystem, so SQLite files can be lost on restart, redeploy, or spin-down. Render's free Postgres is a separate option, but currently expires 30 days after creation and this version of GymOS is SQLite-based; it is not configured to use Postgres without code migration.

## QR attendance

The QR contains a random member token, not personal details. Camera access normally requires localhost or HTTPS. The first scan/check-in records entry; a second scan on the same date records exit.

## Security and limitations

This is an academic prototype. Payments are records only; no live payment gateway is configured. Email/SMS alerts are not configured. Change demo passwords immediately, use a strong `GYM_SECRET_KEY`, enable HTTPS, and review privacy/security requirements before real use.


## Login and member payment update
- Separate Admin, Reception, Member, and Trainer login portal selection; selected portal must match the account role.
- Member registration requires an active membership plan, a payment amount greater than zero, and a payment method. Account, membership, and payment are saved together in one database transaction.
