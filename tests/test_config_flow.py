"""Test SkyBellGen config flow."""

from unittest.mock import PropertyMock, patch

from aioskybellgen import Skybell
from aioskybellgen.exceptions import SkybellAuthenticationException
from homeassistant import config_entries, data_entry_flow
from homeassistant.const import CONF_PASSWORD
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.skybellgen.const import CONF_KEEP_TURN, DOMAIN

from .const import MOCK_CONFIG, PASSWORD, USER_ID


# This fixture bypasses the actual setup of the integration
# since we only want to test the config flow. We test the
# actual functionality of the integration in other test modules.
@pytest.fixture(autouse=True)
def bypass_setup_fixture():
    """Prevent setup."""
    with patch(
        "custom_components.skybellgen.async_setup_entry",
        return_value=True,
    ):
        yield


# Here we simiulate a successful config flow from the backend.
# Note that we use the `bypass_initialize` fixture here because
# we want the config flow validation to succeed during the test.
async def test_successful_config_flow(hass, bypass_initialize):
    """Test a successful config flow."""
    # Initialize a config flow
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    # Check that the config flow shows the user form as the first step
    assert result["type"] == data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "user"

    # If a user were to enter `test_username` for username and `test_password`
    # for password, it would result in this function call
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input=MOCK_CONFIG
    )

    # Check that the config flow is complete and a new entry is created with
    # the input data
    assert result["type"] == data_entry_flow.FlowResultType.CREATE_ENTRY
    assert result["title"] == "test_email"
    assert result["data"] == MOCK_CONFIG
    assert result["result"]


# In this case, we want to simulate a failure during the config flow.
# We use the `error_initialize_auth` mock
# (note the function parameters) to raise an SkyBellException during
# validation of the input config.
async def test_failed_config_flow(hass, bypass_initialize, error_initialize_auth):
    """Test a failed config flow due to credential validation failure."""

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    assert result["type"] == data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input=MOCK_CONFIG
    )

    assert result["type"] == data_entry_flow.FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_flow_user_already_configured(hass) -> None:
    """Test user initialized flow with duplicate server."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=MOCK_CONFIG,
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}, data=MOCK_CONFIG
    )

    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_flow_user_cannot_connect(
    hass, bypass_initialize, error_initialize
) -> None:
    """Test user initialized flow with unreachable server."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}, data=MOCK_CONFIG
    )
    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "cannot_connect"}


async def test_flow_user_unknown(
    hass, bypass_initialize, error_initialize_exception
) -> None:
    """Test user initialized flow with unreachable server."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}, data=MOCK_CONFIG
    )
    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "unknown"}


async def test_step_reauth(hass, bypass_initialize) -> None:
    """Test the reauth flow."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=USER_ID, data=MOCK_CONFIG)
    entry.add_to_hass(hass)

    result = await entry.start_reauth_flow(hass)

    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={CONF_PASSWORD: PASSWORD},
    )
    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"


async def test_step_reauth_recover(hass, bypass_initialize) -> None:
    """Test the reauth flow fails and recovers."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=USER_ID, data=MOCK_CONFIG)
    entry.add_to_hass(hass)

    result = await entry.start_reauth_flow(hass)

    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    with patch(
        "custom_components.skybellgen.Skybell.async_initialize",
        side_effect=SkybellAuthenticationException,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={CONF_PASSWORD: PASSWORD},
        )

    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={CONF_PASSWORD: PASSWORD},
    )
    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"


async def test_step_reauth_skybell_exception(
    hass, bypass_initialize, error_initialize
) -> None:
    """Test the reauth flow fails for SkyBell exception."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=USER_ID, data=MOCK_CONFIG)
    entry.add_to_hass(hass)

    result = await entry.start_reauth_flow(hass)

    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={CONF_PASSWORD: PASSWORD},
    )

    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_step_reauth_exception(
    hass, bypass_initialize, error_initialize_exception
) -> None:
    """Test the reauth flow fails for SkyBell exception."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=USER_ID, data=MOCK_CONFIG)
    entry.add_to_hass(hass)

    result = await entry.start_reauth_flow(hass)

    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={CONF_PASSWORD: PASSWORD},
    )

    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["errors"] == {"base": "unknown"}


async def test_step_reconfigure(hass, bypass_initialize) -> None:
    """Test the confirm flow succeeds."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=USER_ID, data=MOCK_CONFIG)
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)

    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    with patch.object(
        Skybell,
        "user_id",
        new_callable=PropertyMock,
    ) as mock:
        mock.return_value = USER_ID
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={CONF_PASSWORD: PASSWORD},
        )

    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"


async def test_step_reconfigure_auth_failure(
    hass, bypass_initialize, error_initialize_auth
) -> None:
    """Test the confirm flow succeeds."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=USER_ID, data=MOCK_CONFIG)
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)

    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    with patch.object(
        Skybell,
        "user_id",
        new_callable=PropertyMock,
    ) as mock:
        mock.return_value = USER_ID
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={CONF_PASSWORD: PASSWORD},
        )

    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


@pytest.mark.parametrize(
    ("options", "default"), [({}, True), ({CONF_KEEP_TURN: False}, False)]
)
async def test_options_flow(hass, options, default) -> None:
    """Test the options form, and that saving a change reloads the entry once."""
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=USER_ID, data=MOCK_CONFIG, options=options
    )
    entry.add_to_hass(hass)
    with (
        patch(
            "custom_components.skybellgen.async_setup_entry", return_value=True
        ) as setup,
        patch("custom_components.skybellgen.async_unload_entry", return_value=True),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["type"] == data_entry_flow.FlowResultType.FORM
        assert result["step_id"] == "init"
        assert result["data_schema"]({}) == {CONF_KEEP_TURN: default}

        result = await hass.config_entries.options.async_configure(
            result["flow_id"], user_input={CONF_KEEP_TURN: not default}
        )
        await hass.async_block_till_done()

    assert result["type"] == data_entry_flow.FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_KEEP_TURN: not default}
    assert setup.call_count == 2
