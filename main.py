import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
import requests

THIS_DIR: str = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE: str = os.path.join(THIS_DIR, "server_config.json")
OUTRAGE_FILE: str = os.path.join(THIS_DIR, "network_outrage.json")
WEBHOOK_FILE: str = os.path.join(THIS_DIR, "webhook.txt")


# curl ipinfo.io/ip -> find IPv4
# curl ifconfig.me -> find IPv6


# region get information
def attempt_reboot() -> None:
  """
    Will reboot the server to re-launch internet when it gets stuck.
    """
  try:
    subprocess.run(["/usr/bin/systemctl", "reboot"], check=False, timeout=15)
  except Exception as e:
    print(f"Failed to trigger reboot: {e}")


def _ping_host(host: str) -> bool:
  """
    Pings a host 4 times and returns True if at least one reply succeeds.
    """
  flag = "-c" if os.name == "posix" else "-n"
  try:
    result = subprocess.run(
        ["ping", flag, "4", host],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    output = f"{result.stdout}\n{result.stderr}"
    if result.returncode == 0:
      return True
    if re.search(r"\b100%\s*(packet\s*)?loss\b", output, re.IGNORECASE):
      return False
    return False
  except Exception as e:
    print(f"Ping error for {host}: {e}")
    return False


def verify_network_connection(
    ip_to_ping: str = "8.8.8.8", gateway: str = "192.168.50.1"
) -> tuple[bool, bool]:
  """
    Launch 4 pings to detect network connection.
    Returns: (is_contact_internet, is_contact_gateway)
    """
  is_contact_internet: bool = _ping_host(ip_to_ping)
  is_contact_gateway: bool = True

  if not is_contact_internet:
    is_contact_gateway = _ping_host(gateway)

  print(
      f"Internet reachable: {is_contact_internet}, Gateway reachable:"
      f" {is_contact_gateway}"
  )
  return is_contact_internet, is_contact_gateway


def __get_ip() -> str:
  """Return the home's public IPv4 address, bypassing the VPN."""
  try:
    result = subprocess.run(
        [
            "curl",
            "-4",
            "--interface",
            "192.168.50.2",
            "--fail",
            "--silent",
            "--show-error",
            "--max-time",
            "10",
            "https://api.ipify.org",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()
  except Exception as e:
    exit(f"Error {e}, failed to fetch public IP")


def __get_webhook() -> str:
  try:
    with open(WEBHOOK_FILE, "r") as f:
      webhook = f.read().strip()
    if not webhook:
      exit("ERROR 500 : No Webhook setup or accessible")
    return webhook
  except Exception as e:
    exit(f"Error {e}, {WEBHOOK_FILE} not found")


def verify_ip() -> tuple[bool, str]:
  """
    Will verify if the server IP changed and what the actual one is.
    Returns: (is_same_ip, detected_ip)
    """
  ip = __get_ip()
  with open(CONFIG_FILE, "r") as f:
    server_info = json.load(f)

  is_same_ip: bool = server_info.get("server_ip") == ip
  return is_same_ip, ip


def __is_network_already_down() -> bool:
  try:
    with open(OUTRAGE_FILE, "r") as f:
      data = json.load(f) or {}
      return bool(data.get("is_down", False))
  except FileNotFoundError:
    return False
  except Exception as e:
    exit(f"501: {e} likely the outrage state file is corrupted or inaccessible")


# endregion


# region send information
def send_discord_message(message: str) -> None:
  data = {"content": message}
  try:
    with open(CONFIG_FILE, "r") as f:
      webhook_url = json.load(f)["webhook"]
    response = requests.post(webhook_url, json=data, timeout=10)
    if response.status_code == 204:
      print("Message sent successfully!")
    else:
      print(
          f"Failed to send message: {response.status_code}, {response.text}"
      )
  except Exception as e:
    print(f"Failed to send Discord message: {e}")


# endregion


# region set information
def __update_ip(new_ip: str) -> None:
  try:
    with open(CONFIG_FILE, "r") as f:
      server_conf = json.load(f)
    if not server_conf:
      is_first_launch()
      with open(CONFIG_FILE, "r") as f:
        server_conf = json.load(f)
  except Exception as e:
    exit(f'Error : {e} likely "server_config.json" not present')

  server_conf["server_ip"] = new_ip

  try:
    with open(CONFIG_FILE, "w") as f:
      json.dump(server_conf, f, indent=2)
  except Exception as e:
    exit(
        f'Error: {e} Error while writing in "server_config.json" was likely in'
        " use"
    )


def is_first_launch() -> None:
  """
    Generate the basic server information needed for the usage of the script.
    """
  if not os.path.isfile(CONFIG_FILE):
    base_config: dict = {
        "server_ip": __get_ip(),
        "webhook": __get_webhook(),
    }
    with open(CONFIG_FILE, "w") as f:
      json.dump(base_config, f, indent=2)

  if not os.path.isfile(OUTRAGE_FILE):
    base_outrage: dict = {
        "is_down": False,
        "initial_time": datetime.now(timezone.utc).isoformat(),
        "is_gateway_connected": True,
    }
    with open(OUTRAGE_FILE, "w") as f:
      json.dump(base_outrage, f, indent=2)


# endregion


# region logging
def __stop_outrage() -> None:
  with open(OUTRAGE_FILE, "w") as f:
    json.dump({}, f)


def network_outrage(is_connected_gateway: bool) -> None:
  try:
    with open(OUTRAGE_FILE, "r") as f:
      data = json.load(f) or {}
  except (FileNotFoundError, json.JSONDecodeError):
    data = {}

  now = datetime.now(timezone.utc)

  # First detection of downtime
  if not data.get("is_down"):
    data["is_down"] = True
    data["initial_time"] = now.isoformat()
    data["is_gateway_connected"] = is_connected_gateway
    with open(OUTRAGE_FILE, "w") as f:
      json.dump(data, f, indent=2)
    return

  data["is_gateway_connected"] = is_connected_gateway

  # Downtime has lasted longer than 30 minutes
  initial_time = datetime.fromisoformat(data["initial_time"])
  if (now - initial_time) > timedelta(minutes=30):
    last_reboot_str = data.get("last_reboot_time")
    recently_rebooted = False
    if last_reboot_str:
      last_reboot_time = datetime.fromisoformat(last_reboot_str)
      recently_rebooted = (now - last_reboot_time) <= timedelta(minutes=30)

    if not recently_rebooted:
      data["last_reboot_time"] = now.isoformat()
      with open(OUTRAGE_FILE, "w") as f:
        json.dump(data, f, indent=2)
      attempt_reboot()
    else:
      with open(OUTRAGE_FILE, "w") as f:
        json.dump(data, f, indent=2)
  else:
    with open(OUTRAGE_FILE, "w") as f:
      json.dump(data, f, indent=2)


# endregion


def outrage_calculation() -> None:
  with open(OUTRAGE_FILE, "r") as f:
    outrage_info = json.load(f) or {}

  if "initial_time" not in outrage_info:
    return

  outrage_time = datetime.fromisoformat(outrage_info["initial_time"])
  is_connected_router = outrage_info.get("is_gateway_connected", True)
  connection_state = (
      "was disconnected from the internet"
      if is_connected_router
      else "lost connection to the router"
  )
  duration = datetime.now(timezone.utc) - outrage_time
  send_discord_message(
      f"Network outage started on {outrage_time.isoformat()} UTC. The server"
      f" {connection_state} for {duration}."
  )


def main() -> None:
  is_first_launch()

  is_network_outrage: bool = __is_network_already_down()
  is_connected_internet, is_connected_gateway = verify_network_connection()

  if not is_connected_internet:
    network_outrage(is_connected_gateway)
    exit("502: Network Connection Not active.")

  if is_network_outrage and is_connected_internet:
    outrage_calculation()
    __stop_outrage()

  is_same_ip, detected_ip = verify_ip()
  if not is_same_ip:
    __update_ip(new_ip=detected_ip)
    send_discord_message(
        f"The Server IP has changed, here is the new IP: {detected_ip}"
    )


if __name__ == "__main__":
  main()