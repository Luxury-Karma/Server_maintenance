import os
import json
import requests
import re
from datetime import datetime as time
THIS_DIR: str = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE: str = os.path.join(THIS_DIR, 'server_config.json')
OUTRAGE_FILE: str = os.path.join(THIS_DIR, 'network_outrage.json')
WEBHOOK_FILE: str = os.path.join(THIS_DIR, 'webhook.txt')


# curl ipinfo.io/ip -> find IPv4
# curl ifconfig.me -> find IPv6

# region get information

def verify_network_connection(ip_to_ping: str = '8.8.8.8', gateway: str = '192.168.0.1') -> {bool, bool}:
    """
    Launch 4 pings to detect network connection, if no ping are able to go at destination it will start logging the down time
    :param ip_to_ping: The IP to ping to see if network is on
    :param gateway: The IP of the gateway of the network
    :return: if the connection to the internet and the gateway work
    """
    is_contact_gateway: bool = True  # hold if we can contact gateway
    is_contact_internet: bool  # hold if we can contact internet

    ping_command: str = f'ping {"-c" if os.name == "posix" else "-n"} 4 '  # set up with environment the command
    command: str = os.popen(ping_command+ip_to_ping).read()
    connection_error = re.search(pattern=r'100%', string=command)  # Meaning we do not access the internet
    print(f"command received : {command}")
    is_contact_internet = connection_error is None
    print(f"connections error detection status : {connection_error}, {is_contact_internet}")

    # Verify access to gateway
    if not is_contact_internet:
        command = os.popen(ping_command+gateway).read()
        connection_error = re.search(pattern=r'100%', string=command)
        is_contact_gateway = connection_error is not None

    return is_contact_internet, is_contact_gateway


def __get_ip() -> str:
    return os.popen('curl ipinfo.io/ip').read().strip()


def __get_webhook() -> str:
    webhook:str
    try:
        with open('webhook.txt', 'r') as f:
            webhook = f.read().strip()
            f.close()
        if webhook == '' or webhook is None:
            exit('ERROR 500 : No Webhook setup or accessible')
    except Exception as e:
        exit(f'Error {e}, webhook.txt not found')
    return webhook


def verify_ip() -> {bool | str}:
    """
    Will verify if the server IP changed and what the actual one is
    :return: True if Ip is the same as in the config file, IP found
    """
    is_same_ip: bool = True
    ip = __get_ip()
    server_info: dict

    with open(CONFIG_FILE) as f:
        server_info = json.loads(f.read())
        f.close()

    if server_info['server_ip'] != ip:
        is_same_ip = False

    return is_same_ip, ip


def __is_network_already_down() -> bool:
    try:
        with open(OUTRAGE_FILE, 'r') as f:
            return json.load(f)['is_down']
    except Exception as e:
        exit(f'501: {e} likely the server configuration file is not present')

# endregion


# region send information
def send_discord_message(message: str):
    data = {
        "content": message
    }
    with open(CONFIG_FILE, 'r') as f:
        response = requests.post(json.load(f)['webhook'], json=data)

    if response.status_code == 204:
        print("Message sent successfully!")
    else:
        print(f"Failed to send message: {response.status_code}, {response.text}")

# endregion


# region set information


def __update_ip(new_ip: str) -> None:
    server_conf: dict
    try:
        with open(CONFIG_FILE, 'r') as f:
            server_conf = json.load(f)
            f.close()
        if server_conf is None:
            is_first_launch()  # likely the file was empty, we will just regenerate it.
    except Exception as e:
        exit(f'Error : {e} likely "server_config.json" not present')

    server_conf['server_ip'] = new_ip

    try:
        with open(CONFIG_FILE, 'w') as f:
            json.dump(server_conf, f)
            f.close()
    except Exception as e:
        exit(f'Error: {e} Error while writing in "server_config.json" was likely in use')


def is_first_launch() -> None:
    """
    Generate the basic server information needed for the usage of the script.
    :return: None
    """

    if not os.path.isfile(CONFIG_FILE):
        base_config: dict = {
            'server_ip': __get_ip(),
            'webhook': __get_webhook()
        }
        with open(CONFIG_FILE, 'w') as f:
            json.dump(base_config, f)
            f.close()
    if os.path.isfile(OUTRAGE_FILE):
        return

    base_config: dict = {
        'is_down': False,
        'initial_time': f'{time.utcnow()}',
        'is_gateway_connected': True
    }
    with open(OUTRAGE_FILE, 'w') as f:
        json.dump(base_config, f)
        f.close()

    return


# endregion


# region logging

def __stop_outrage():
    try:
        outrage_data: dict
        with open(OUTRAGE_FILE, 'r') as f:
            outrage_data = json.load(f)
            f.close()
        outrage_data['is_down'] = False
        with open(OUTRAGE_FILE, 'w') as f:
            json.dump(outrage_data, f)
            f.close()
    except Exception as e:
        exit(f'505: {e} was not able to update the outrage file')


def network_outrage(is_connected_gateway: bool):
    # First time network is down
    if not os.path.isfile(OUTRAGE_FILE):
        print("First time the network is down")
        with open(OUTRAGE_FILE, 'w') as f:
            original_data: dict = {
                'is_down': True,
                'initial_time': time.utcnow(),
                'is_gateway_connected': is_connected_gateway
            }
            json.dump(original_data, f)
            f.close()
        return

    # Get the information about the downtime
    down_time_data: dict
    with open(OUTRAGE_FILE, 'r') as f:
        down_time_data = json.load(f)

    # Set the first detection of the network downtime
    if not down_time_data['is_down']:
        print("down activated")
        down_time_data['is_down'] = True
        down_time_data['initial_time'] = time.utcnow().isoformat()
        down_time_data['is_gateway_connected'] = is_connected_gateway
        with open(OUTRAGE_FILE, 'w') as f:
            json.dump(down_time_data, f)


# endregion

def outrage_calculation():
    outrage_info: dict
    with open(OUTRAGE_FILE, 'r') as f:
        outrage_info = json.load(f)
        f.close()
    outrage_time: time = time.fromisoformat(outrage_info['initial_time'])
    is_was_connected_to_router: bool = True
    connection_state: str = "was disconnected from the internet" if is_was_connected_to_router else "Lost connection to the router"
    send_discord_message(f'Network outrage append on {outrage_time} UTC. The server {connection_state} for {(time.utcnow() - outrage_time)}')


def main():
    is_first_launch()  # Verify if the needed file is present
    is_same_ip: bool   # verify if the detected IP is the same as the stored one
    detected_ip: str   # hold the detected public IP

    is_network_outrage: bool = __is_network_already_down()
    is_connected: {bool, bool} = verify_network_connection()  # Ensure Server has a network connection
    print(f"is connected status : {is_connected}")
    if not is_connected[0]:
        network_outrage(is_connected[1])
        exit('502: Network Connection Not active.')

    if is_network_outrage and is_connected[0]:
        outrage_calculation()
        __stop_outrage()

    is_same_ip, detected_ip = verify_ip()
    if not is_same_ip:  # Update the new information and contact the setup discord server with the new information
        __update_ip(new_ip=detected_ip)
        send_discord_message(f'The Server Ip has changed, here is the new IP: {detected_ip}')


if __name__ == '__main__':
    main()
