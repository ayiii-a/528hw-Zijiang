"""HW8 client: sends the requests of the HW3 http-client, one per second, and prints the X-Server-Zone header.

    python client.py <load balancer IP> [-p 80] [-n 0] [--interval 1] [--csv run.csv] [-r 1]

Each request is what the provided client sends: GET <bucket>/<webdir>/<n>.html (no leading slash) with the
headers X-country, X-client-IP, X-gender, X-age, X-income and X-time, values drawn from the same lists.
Every request opens a new TCP connection, so the load balancer picks a backend for each one.
One line per request (times in UTC, like the VM journals). Ctrl+C (or -n) ends the run and prints a
summary: responses per zone, error periods, and the periods in which a zone served nothing.
"""
import argparse
import csv
import http.client
import random
import time
from collections import Counter
from datetime import datetime, timezone

COUNTRIES = [
    "Afghanistan", "Albania", "Algeria", "Andorra", "Angola", "Antigua and Barbuda", "Argentina", "Armenia",
    "Australia", "Austria", "Azerbaijan", "Bahamas", "Bahrain", "Bangladesh", "Barbados", "Belarus", "Belgium",
    "Belize", "Benin", "Bhutan", "Bolivia", "Bosnia and Herzegovina", "Botswana", "Brazil", "Brunei", "Bulgaria",
    "Burkina Faso", "Burundi", "Cabo Verde", "Cambodia", "Cameroon", "Canada", "Central African Republic", "Chad",
    "Chile", "China", "Colombia", "Comoros", "Congo, Democratic Republic of the", "Congo, Republic of the",
    "Costa Rica", "Cote dIvoire", "Croatia", "Cuba", "Cyprus", "Czechia", "Denmark", "Djibouti", "Dominica",
    "Dominican Republic", "Ecuador", "Egypt", "El Salvador", "Equatorial Guinea", "Eritrea", "Estonia", "Eswatini",
    "Ethiopia", "Fiji", "Finland", "France", "Gabon", "Gambia", "Georgia", "Germany", "Ghana", "Greece", "Grenada",
    "Guatemala", "Guinea", "Guinea-Bissau", "Guyana", "Haiti", "Honduras", "Hungary", "Iceland", "India",
    "Indonesia", "Iran", "Iraq", "Ireland", "Israel", "Italy", "Jamaica", "Japan", "Jordan", "Kazakhstan", "Kenya",
    "Kiribati", "Kosovo", "Kuwait", "Kyrgyzstan", "Laos", "Latvia", "Lebanon", "Lesotho", "Liberia", "Libya",
    "Liechtenstein", "Lithuania", "Luxembourg", "Madagascar", "Malawi", "Malaysia", "Maldives", "Mali", "Malta",
    "Marshall Islands", "Mauritania", "Mauritius", "Mexico", "Micronesia", "Moldova", "Monaco", "Mongolia",
    "Montenegro", "Morocco", "Mozambique", "Myanmar", "Namibia", "Nauru", "Nepal", "Netherlands", "New Zealand",
    "Nicaragua", "Niger", "Nigeria", "North Korea", "North Macedonia", "Norway", "Oman", "Pakistan", "Palau",
    "Palestine", "Panama", "Papua New Guinea", "Paraguay", "Peru", "Philippines", "Poland", "Portugal", "Qatar",
    "Romania", "Russia", "Rwanda", "Saint Kitts and Nevis", "Saint Lucia", "Saint Vincent and the Grenadines",
    "Samoa", "San Marino", "Sao Tome and Principe", "Saudi Arabia", "Senegal", "Serbia", "Seychelles",
    "Sierra Leone", "Singapore", "Slovakia", "Slovenia", "Solomon Islands", "Somalia", "South Africa",
    "South Korea", "South Sudan", "Spain", "Sri Lanka", "Sudan", "Suriname", "Sweden", "Switzerland", "Syria",
    "Taiwan", "Tajikistan", "Tanzania", "Thailand", "Timor-Leste", "Togo", "Tonga", "Trinidad and Tobago",
    "Tunisia", "Turkey", "Turkmenistan", "Tuvalu", "Uganda", "Ukraine", "United Arab Emirates (UAE)",
    "United Kingdom", "United States of America (USA)", "Uruguay", "Uzbekistan", "Vanuatu",
    "Vatican City (Holy See)", "Venezuela", "Vietnam", "Yemen", "Zambia", "Zimbabwe"]
GENDERS = ["Male", "Female"]
AGES = ["0-16", "17-25", "26-35", "36-45", "46-55", "56-65", "66-75", "76+"]
INCOMES = ["0-10k", "10k-20k", "20k-40k", "40k-60k", "60k-100k", "100k-150k", "150k-250k", "250k+"]
MERGE = 3.0        # errors less than this many seconds apart belong to the same error period
GAP = 10.0         # seconds without a response from a zone that count as "the zone served nothing"


def make_request(rng, bucket, webdir, index):
    path = f"{bucket}/{webdir}/{rng.randint(0, index)}.html"
    headers = {
        "X-country": rng.choice(COUNTRIES),
        "X-client-IP": ".".join(str(rng.randint(1, 254)) for _ in range(4)),
        "X-gender": rng.choice(GENDERS),
        "X-age": rng.choice(AGES),
        "X-income": rng.choice(INCOMES),
        "X-time": datetime.now().strftime("%Y-%m-%d ") + f"{rng.randint(0, 23):02d}:00:00",
    }
    return path, headers


def send(host, port, path, headers, timeout):
    """(status, zone, error): one request on a new connection."""
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", path, headers=headers)
        r = conn.getresponse()
        r.read()
        return r.status, r.getheader("X-Server-Zone") or "-", ""
    except OSError as e:                       # refused, reset, timed out, ...
        return None, "-", type(e).__name__
    finally:
        conn.close()


def hms(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%H:%M:%S.%f")[:-3]


def summary(rows):
    """Responses per zone, error periods, and gaps in which a zone served nothing (rows: t, status, zone, err)."""
    ok = [r for r in rows if r[1] is not None]
    zones = Counter(r[2] for r in ok)
    print(f"\n{len(rows)} requests, {len(ok)} answered, {len(rows) - len(ok)} errors")
    for z, n in sorted(zones.items()):
        print(f"  {z:16} {n:6}  {n / len(ok):6.1%} of answered requests")
    print(f"  status codes: {dict(sorted(Counter(r[1] for r in ok).items()))}")
    runs, cur = [], []
    for r in rows:                             # consecutive requests that failed, with the answered ones between
        if r[1] is None:
            cur.append(r)
        elif cur and r[0] - cur[-1][0] > MERGE:  # a long stretch of answers closes the error period
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    for run in runs:
        print(f"error period: first {hms(run[0][0])}, last {hms(run[-1][0])} UTC, {len(run)} errors "
              f"({', '.join(sorted(set(r[3] for r in run)))})")
    for z in sorted(zones):
        times = [r[0] for r in ok if r[2] == z]
        for a, b in zip(times, times[1:]):
            if b - a > GAP:
                print(f"{z} served nothing between {hms(a)} and {hms(b)} UTC ({b - a:.1f} s)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("host", help="load balancer IP (or any server)")
    p.add_argument("-p", "--port", type=int, default=80)
    p.add_argument("-b", "--bucket", default="528-zz-hw2")
    p.add_argument("-w", "--webdir", default="pages")
    p.add_argument("-i", "--index", type=int, default=11999, help="largest file index")
    p.add_argument("-n", "--num", type=int, default=0, help="number of requests, 0 = until Ctrl+C")
    p.add_argument("--interval", type=float, default=1.0, help="seconds between requests")
    p.add_argument("-t", "--timeout", type=float, default=2.0)
    p.add_argument("-r", "--random", type=int, default=1, help="random seed")
    p.add_argument("--csv", help="also write every request to this CSV file")
    a = p.parse_args()

    rng = random.Random(a.random)
    out = open(a.csv, "w", newline="") if a.csv else None
    log = csv.writer(out) if out else None
    if log:
        log.writerow(["utc_time", "epoch", "seq", "status", "zone", "latency_ms", "error", "path", "country"])
    rows, seq, tick = [], 0, time.time()
    try:
        while not a.num or seq < a.num:
            time.sleep(max(0.0, tick - time.time()))
            while tick <= time.time():         # next tick; ticks missed during a slow request are skipped
                tick += a.interval
            path, headers = make_request(rng, a.bucket, a.webdir, a.index)
            t = time.time()
            status, zone, err = send(a.host, a.port, path, headers, a.timeout)
            ms = (time.time() - t) * 1000
            seq += 1
            rows.append((t, status, zone, err))
            print(f"{hms(t)}  #{seq:<5} {status or 'ERROR':>5}  {zone:14} {ms:6.0f} ms  {err or path}", flush=True)
            if log:
                log.writerow([hms(t), f"{t:.3f}", seq, status or "", zone, f"{ms:.0f}", err, path, headers["X-country"]])
                out.flush()
    except KeyboardInterrupt:
        pass
    if out:
        out.close()
    if rows:
        summary(rows)


if __name__ == "__main__":
    main()
