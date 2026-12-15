"""OpenAI-style function schemas for the agent half."""

_EMPTY_PARAMETERS = {"type": "object", "properties": {}, "additionalProperties": False}

THETA_NODE_STATUS = {
    "name": "theta_node_status",
    "description": "Report Theta Edge Node status, install path, uptime settings, local reward totals, and the node wallet's TFUEL balance and USD value. Never returns a private key.",
    "parameters": _EMPTY_PARAMETERS,
}

THETA_WALLET_ADDRESS = {
    "name": "theta_wallet_address",
    "description": "Return the Theta Edge Node's public wallet address, whether the Hermes vault holds its login, and the TFUEL balance. Never returns a private key or password.",
    "parameters": _EMPTY_PARAMETERS,
}

THETA_NODE_CONTROL = {
    "name": "theta_node_control",
    "description": "Control the local Theta Edge Node: status, start (launch the installed app), stop, recheck (rescan the machine for an installed node and enable it), or install (download the verified official installer and run it).",
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["status", "start", "stop", "recheck", "install"],
                "description": "Control action to perform.",
            }
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}

THETA_WALLET_SEND = {
    "name": "theta_wallet_send",
    "description": "Send TFUEL from the Theta Edge Node wallet to a Theta address. Only works when the user enabled agent spending in the Theta Edge Node page and the amount is within the configured per-transaction ceiling; the wallet password must be stored in the Hermes vault. Never returns a private key or password.",
    "parameters": {
        "type": "object",
        "properties": {
            "to": {"type": "string", "description": "0x-prefixed 40-hex Theta destination address."},
            "amount_tfuel": {"type": "number", "description": "Amount of TFUEL to send."},
            "reason": {"type": "string", "description": "Short note recorded with the transfer for the user's audit trail."},
        },
        "required": ["to", "amount_tfuel"],
        "additionalProperties": False,
    },
}

THETA_TEC_SWEEP = {
    "name": "theta_tec_sweep",
    "description": "Manage automatic TFUEL sweeps from the Edge Node wallet to the user's Theta EdgeCloud billing deposit address. Actions: status, configure (set the TEC receive address and/or enabled flag), sweep_now (transfer balance minus reserve if above the minimum). Never returns a private key or password.",
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["status", "configure", "sweep_now"]},
            "tec_receive_address": {"type": "string", "description": "Theta EdgeCloud billing TFUEL deposit address (0x-prefixed)."},
            "enabled": {"type": "boolean", "description": "Turn automatic sweeping on or off."},
            "min_tfuel": {"type": "number", "description": "Minimum wallet balance before a sweep runs."},
            "reserve_tfuel": {"type": "number", "description": "TFUEL kept in the wallet for transaction fees."},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
}
