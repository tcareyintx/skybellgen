"""Test SkyBellGen camera."""

# camera.py is left out of coverage: its entities are not set up in the tests
# (see the remove_platforms fixture). The ICE server handling is tested directly.

# pylint: disable=protected-access

import copy
import json
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry
from webrtc_models import RTCIceServer

from custom_components.skybellgen.camera import CAMERA_TYPES, SkybellLiveStreamCamera
from custom_components.skybellgen.const import CONF_KEEP_TURN, DOMAIN
from custom_components.skybellgen.coordinator import SkybellDeviceDataUpdateCoordinator
from custom_components.skybellgen.kvs import (
    KVSEndpointData,
    parse_kvs_response,
    stun_only_ice_servers,
    stun_urls,
)

from .conftest import get_livestream, get_two_devices
from .const import MOCK_CONFIG

KVS_STUN = "stun:stun.kinesisvideo.us-east-2.amazonaws.com:443"
TURN_ONLY = {"urls": ["turn:a:443", "turns:a:443"], "username": "u", "credential": "c"}


async def test_kvs(
    hass,
):
    """Test kvs services parser."""
    data = get_livestream()
    kvs_ep: KVSEndpointData = parse_kvs_response(data, "frontdoor")

    assert kvs_ep.region == "us-east-2"
    assert (
        kvs_ep.channel_arn
        == "arn:aws:kinesisvideo:us-east-2:"
        + "someotherstuff:channel/channel_id/client_id"
    )
    assert kvs_ep.service == "kinesisvideo"
    assert kvs_ep.channel_id == "channel_id"
    assert kvs_ep.client_id == "client_id"
    assert kvs_ep.ws_endpoint == "wss://kinesisvideo.us-east-2.amazonaws.com"
    assert kvs_ep.ice_servers.startswith(
        '[{"urls":"stun:stun.kinesisvideo.'
        + 'us-east-2.amazonaws.com:443"},{"credential":"a'
    )
    assert kvs_ep.access_key.startswith("keyid")
    assert kvs_ep.secret_key.startswith("key")
    assert kvs_ep.session_token.startswith("longtoken")
    assert kvs_ep.expiration.startswith("2025-07-")


async def test_kvs_exc(
    hass,
):
    """Test kvs services parser for exception."""
    data = get_livestream(nows=True)

    with pytest.raises(ValueError):
        assert parse_kvs_response(data, "frontdoor")


@pytest.mark.parametrize(
    ("urls", "expected"),
    [
        ("stun:a:3478", ["stun:a:3478"]),
        (["STUN:a", "turn:b", "stuns:c", "turns:d"], ["STUN:a", "stuns:c"]),
        ([1, None, "stun:a"], ["stun:a"]),
        (None, []),
        ({"urls": "stun:a"}, []),
        (7, []),
    ],
)
def test_stun_urls(urls, expected):
    """Test that only STUN URLs are kept, whatever shape urls has."""
    assert stun_urls(urls) == expected


def test_stun_only_ice_servers():
    """Test that TURN entries and credentials are dropped."""
    mixed = {"urls": ["stun:b", "turn:b"], "username": "u", "credential": "c"}
    assert stun_only_ice_servers(get_livestream()["ice"] + [mixed]) == [
        {"urls": [KVS_STUN]},
        {"urls": ["stun:b"]},
    ]
    assert not stun_only_ice_servers([TURN_ONLY, {}, None])


def test_kvs_stun_only():
    """Test that the KVS ICE servers for go2rtc are STUN only when asked."""
    data = get_livestream()
    kvs_ep = parse_kvs_response(data, "frontdoor", keep_turn=False)
    assert json.loads(kvs_ep.ice_servers) == [{"urls": [KVS_STUN]}]

    data["ice"] = [TURN_ONLY]
    assert parse_kvs_response(data, "frontdoor", keep_turn=False).ice_servers == "[]"


@pytest.mark.parametrize("keep_turn", [True, False])
def test_kvs_ice_log_redacted(caplog, keep_turn):
    """Test that the ICE servers are logged as a summary, without credentials."""
    data = get_livestream()
    data["ice"][1]["credential"] = "cred-SENTINEL"
    data["ice"].append({"urls": ["relay.example?token=SENTINEL", "x:SENTINEL", 7]})
    data["ice"].append(None)
    data["ice"].append({"urls": "stun:stun.example:3478?SENTINEL"})
    with caplog.at_level(logging.DEBUG, logger="custom_components.skybellgen.kvs"):
        parse_kvs_response(data, "frontdoor", keep_turn=keep_turn)
    assert "URLs by scheme" in caplog.text
    assert "SENTINEL" not in caplog.text
    if keep_turn:
        assert "'other': 3" in caplog.text
    assert "'stun': 2" in caplog.text


def _live_camera(hass, options: dict) -> SkybellLiveStreamCamera:
    """Return a live stream camera on an entry with the given options."""
    entry = MockConfigEntry(domain=DOMAIN, data=MOCK_CONFIG, options=options)
    entry.add_to_hass(hass)
    coordinator = SkybellDeviceDataUpdateCoordinator(hass, entry, get_two_devices()[0])
    camera = SkybellLiveStreamCamera(coordinator, CAMERA_TYPES[2])
    camera.hass = hass
    camera.entity_id = "camera.front_door_live_stream"
    return camera


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({}, get_livestream()["ice"]),
        ({CONF_KEEP_TURN: True}, get_livestream()["ice"]),
        ({CONF_KEEP_TURN: False}, [{"urls": [KVS_STUN]}]),
    ],
)
async def test_go2rtc_url_ice_servers(hass, options, expected):
    """Test the ICE servers go2rtc is given for the doorbell connection."""
    camera = _live_camera(hass, options)
    start = AsyncMock(return_value=get_livestream())
    with patch.object(camera._device, "async_start_livestream", start):
        await camera._async_start_livestream()

    fragment = camera._get_go2rtc_url().split("#ice_servers=", 1)[1]
    assert json.loads(fragment) == expected


def _ha_ice_servers() -> list[RTCIceServer]:
    """Return ICE servers shaped like HA's: a STUN string, a mixed list, a TURN."""
    return [
        RTCIceServer(urls="stun:stun.home-assistant.io:3478"),
        RTCIceServer(
            urls=["stun:stun.cloudflare.com:3478", "turn:turn.cloudflare.com:3478"],
            username="user",
            credential="cred",
        ),
        RTCIceServer(urls="turns:turn.cloudflare.com:5349", credential="cred"),
    ]


@pytest.mark.parametrize(
    ("options", "servers", "expected"),
    [
        (
            {},
            _ha_ice_servers(),
            [
                {"urls": ["stun:stun.home-assistant.io:3478"]},
                {
                    "urls": [
                        "stun:stun.cloudflare.com:3478",
                        "turn:turn.cloudflare.com:3478",
                    ],
                    "username": "user",
                    "credential": "cred",
                },
                {"urls": ["turns:turn.cloudflare.com:5349"], "credential": "cred"},
            ],
        ),
        (
            {CONF_KEEP_TURN: False},
            _ha_ice_servers(),
            [
                {"urls": ["stun:stun.home-assistant.io:3478"]},
                {"urls": ["stun:stun.cloudflare.com:3478"]},
            ],
        ),
        ({CONF_KEEP_TURN: False}, _ha_ice_servers()[2:], []),
    ],
)
async def test_viewer_offer_ice_servers(hass, options, servers, expected):
    """Test the ICE servers go2rtc is sent for the viewer connection.

    The viewer's own servers must come through unchanged.
    """
    camera = _live_camera(hass, options)
    before = copy.deepcopy(servers)
    config = MagicMock()
    config.configuration.ice_servers = servers
    ws_client = MagicMock(send=AsyncMock())
    with (
        patch(
            "custom_components.skybellgen.camera.Go2RtcWsClient",
            return_value=ws_client,
        ),
        patch.object(camera, "get_serverapi_url", return_value="http://go2rtc"),
        patch.object(camera, "get_serverapi_session"),
        patch.object(camera, "_async_register_go2rtc_stream", AsyncMock()),
        patch.object(
            camera, "async_get_webrtc_client_configuration", return_value=config
        ),
    ):
        await camera.async_handle_async_webrtc_offer("v=0", "session", MagicMock())

    offer = ws_client.send.await_args.args[0]
    assert json.loads(offer.to_json())["value"]["ice_servers"] == expected
    assert servers == before
