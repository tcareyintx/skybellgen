"""AWS Kinesis WebRTC support for the SkyBell Gen Doorbell cameras."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging

from botocore.auth import SigV4QueryAuth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials

from .const import DEFAULT_KEEP_TURN

_LOGGER = logging.getLogger(__name__)

STUN_SCHEMES = ("stun:", "stuns:")
ICE_SCHEMES = ("stun", "stuns", "turn", "turns")


@dataclass
class KVSEndpointData:  # pylint: disable=too-many-instance-attributes
    """Data for KVS endpoint."""

    service: str = ""
    region: str = ""
    ws_endpoint: str = ""
    signed_ws_endpoint: str = ""
    channel_arn: str = ""
    channel_id: str = ""
    client_id: str = ""
    ice_servers: str = ""
    access_key: str = ""
    secret_key: str = ""
    session_token: str = ""
    expiration: str = ""


def sign_ws_endpoint(kvs_endpoint: KVSEndpointData) -> str:
    """Return the signed websocket endpoint."""

    auth_credentials = Credentials(
        access_key=kvs_endpoint.access_key,
        secret_key=kvs_endpoint.secret_key,
        token=kvs_endpoint.session_token,
    )
    sigv4 = SigV4QueryAuth(auth_credentials, kvs_endpoint.service, kvs_endpoint.region)
    aws_request = AWSRequest(
        method="GET",
        url=kvs_endpoint.ws_endpoint,
        params={
            "X-Amz-ChannelARN": kvs_endpoint.channel_arn,
            "X-Amz-ClientId": kvs_endpoint.client_id,
        },
    )
    sigv4.add_auth(aws_request)
    prepared_request = aws_request.prepare()

    url = prepared_request.url
    _LOGGER.debug("WSS Endpoint: %s", url)

    return url


def _server_urls(server: object) -> object:
    """Return an ICE server entry's urls value, or None if it isn't an entry."""
    return server.get("urls") if isinstance(server, dict) else None


def _url_list(urls: object) -> list:
    """Return an ICE server's urls value, one URL or a list of them, as a list."""
    if isinstance(urls, str):
        return [urls]
    return urls if isinstance(urls, list) else []


def stun_urls(urls: object) -> list[str]:
    """Return the STUN URLs of an ICE server's urls value.

    Only the scheme is checked, case-insensitively; values that aren't strings
    are ignored.
    """
    return [
        url
        for url in _url_list(urls)
        if isinstance(url, str) and url.lower().startswith(STUN_SCHEMES)
    ]


def stun_only_ice_servers(servers: list[dict]) -> list[dict]:
    """Return the ICE servers reduced to their STUN URLs, without credentials.

    An entry with no STUN URL is dropped, so an all-TURN list becomes empty and
    go2rtc then uses host candidates only.
    """
    return [
        {"urls": urls}
        for server in servers
        if (urls := stun_urls(_server_urls(server)))
    ]


def _scheme(url: object) -> str:
    """Return an ICE URL's scheme if it is a known one, else "other"."""
    if isinstance(url, str) and ":" in url:
        scheme = url.split(":", 1)[0].lower()
        if scheme in ICE_SCHEMES:
            return scheme
    return "other"


def summarize_ice_servers(servers: list[dict]) -> str:
    """Describe ICE servers by count and URL scheme, without URLs or credentials."""
    schemes = Counter(
        _scheme(url) for server in servers for url in _url_list(_server_urls(server))
    )
    return f"{len(servers)} server(s), URLs by scheme {dict(sorted(schemes.items()))}"


def parse_kvs_response(
    data: dict, device: str, keep_turn: bool = DEFAULT_KEEP_TURN
) -> KVSEndpointData:
    """Parse the Livestream KVS response into KVSEndpointData.

    With keep_turn False, go2rtc is given only the STUN servers (see
    stun_only_ice_servers).
    """

    kvs_endpoint = KVSEndpointData()
    kvs_endpoint.region = data["aws_region"]

    # parse the channel ARN
    kvs_endpoint.channel_arn = data["channelARN"]
    _LOGGER.debug(
        "Livestream Channel ARN for %s is %s", device, kvs_endpoint.channel_arn
    )
    channel_arn = kvs_endpoint.channel_arn.split(":")
    assert channel_arn[0] == "arn"
    assert channel_arn[1] == "aws"
    assert channel_arn[2] == "kinesisvideo"

    kvs_endpoint.service = channel_arn[2]
    channel_parts = channel_arn[-1].split("/")
    assert channel_parts[0] == "channel"

    kvs_endpoint.channel_id = channel_parts[1]
    kvs_endpoint.client_id = channel_parts[2]

    # get the ICE servers
    ice = data["ice"] if keep_turn else stun_only_ice_servers(data["ice"])
    kvs_endpoint.ice_servers = json.dumps(ice, separators=(",", ":"))
    _LOGGER.debug(
        "Livestream ICE servers for %s: %s", device, summarize_ice_servers(ice)
    )

    # credentials and expiration
    credentials = data["credentials"]
    kvs_endpoint.expiration = credentials["Expiration"]
    expiration_ts = datetime.fromisoformat(kvs_endpoint.expiration)
    time_offset = expiration_ts - datetime.now(tz=timezone.utc)
    expiration_period = int(time_offset.total_seconds())
    _LOGGER.debug(
        "Livestream expiration period for %s is %d seconds", device, expiration_period
    )
    kvs_endpoint.access_key = credentials["AccessKeyId"]
    kvs_endpoint.secret_key = credentials["SecretAccessKey"]
    kvs_endpoint.session_token = credentials["SessionToken"]

    # get the ws endpoint
    kvs_endpoint.ws_endpoint = ""
    endpoints = data["endpoints"]
    for endpoint in endpoints:
        if endpoint["Protocol"] == "WSS":
            kvs_endpoint.ws_endpoint = endpoint["ResourceEndpoint"]
            break

    if not kvs_endpoint.ws_endpoint:
        raise ValueError("No WS endpoint found in KVS response")

    # get the signed ws endpoint
    kvs_endpoint.signed_ws_endpoint = data["signedWSS"]
    signed_url = sign_ws_endpoint(kvs_endpoint)
    if signed_url != kvs_endpoint.ws_endpoint:
        _LOGGER.debug("Signed url is different than WSS endpoint. Using signed url")
        kvs_endpoint.signed_ws_endpoint = signed_url

    return kvs_endpoint
