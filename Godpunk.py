#!/usr/bin/env python3
"""
CYTHAN MAINNET
==============

Experimental standalone proof-of-work blockchain.

Consensus:
    - Scrypt PoW
    - BLAKE3-256 state hashing
    - SHA-256d
    - PBKDF2-HMAC-SHA512
    - CYTHANIZE / TRANSMOGRIFY
    - JOAAT state derivation
    - Custom Base58Check-style addresses
    - Deterministic difficulty adjustment
    - Block subsidy halving
    - Automated block scheduling

This is an experimental blockchain implementation.
It is NOT Bitcoin or Litecoin compatible.

Python:
    3.10+

Dependency:
    pip install blake3
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import signal
import threading
import time
import zlib

from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

from blake3 import blake3


# ============================================================
# MAINNET CONFIGURATION
# ============================================================

NETWORK = "CYTHAN-MAINNET"
VERSION = "1.0.0"
CHAIN_ID = "CYTHAN-01"

DATA_DIR = Path("data/cythan_mainnet")
CHAIN_FILE = DATA_DIR / "chain.json"
STATE_FILE = DATA_DIR / "state.json"

P2P_HOST = "127.0.0.1"
P2P_PORT = 18444

# ------------------------------------------------------------
# BLOCK TIMING
# ------------------------------------------------------------

TARGET_BLOCK_TIME = 60

# Automation uses the consensus target directly.
BLOCK_INTERVAL = TARGET_BLOCK_TIME

DIFFICULTY_WINDOW = 60

# ------------------------------------------------------------
# MONETARY POLICY
# ------------------------------------------------------------

INITIAL_REWARD = 50
HALVING_INTERVAL = 210_000
MAX_MONEY = 10_500_000

# ------------------------------------------------------------
# SCRYPT
# ------------------------------------------------------------

SCRYPT_N = 1024
SCRYPT_R = 1
SCRYPT_P = 1
SCRYPT_DKLEN = 32

# ------------------------------------------------------------
# INITIAL POW TARGET
# ------------------------------------------------------------

INITIAL_TARGET = int(
    "0000ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
    16,
)

MAX_TARGET = INITIAL_TARGET

# ------------------------------------------------------------
# DOMAIN SEPARATION
# ------------------------------------------------------------

VECTOR_KEY = b"CYTHAN-MAINNET-V1"

CYTHAN_ADDRESS_VERSION = b"\x3c"

BASE58_ALPHABET = (
    "123456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    "abcdefghijkmnopqrstuvwxyz"
)

P2P_PROTOCOL = "CYTHAN/1"

# Change this before a real network deployment.
MINER_ADDRESS = "CYTHAN-MINER"

RUNNING = True


# ============================================================
# SERIALIZATION
# ============================================================

def canonical(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


# ============================================================
# HASH FUNCTIONS
# ============================================================

def sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def double_sha256(data: bytes) -> bytes:
    return sha256(sha256(data))


def blake3_256(data: bytes) -> bytes:
    return blake3(data).digest(length=32)


def scrypt256(
    data: bytes,
    salt: bytes | None = None,
) -> bytes:

    if salt is None:
        salt = data

    return hashlib.scrypt(
        password=data,
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )


def pbkdf2_sha512(
    data: bytes,
    salt: bytes,
) -> bytes:

    return hashlib.pbkdf2_hmac(
        "sha512",
        data,
        salt,
        2048,
        64,
    )


# ============================================================
# JOAAT
# ============================================================

def joaat(data: bytes) -> int:

    h = 0

    for byte in data:

        h = (
            h + byte
        ) & 0xffffffff

        h = (
            h +
            ((h << 10) & 0xffffffff)
        ) & 0xffffffff

        h ^= h >> 6

    h = (
        h +
        ((h << 3) & 0xffffffff)
    ) & 0xffffffff

    h ^= h >> 11

    h = (
        h +
        ((h << 15) & 0xffffffff)
    ) & 0xffffffff

    return h & 0xffffffff


# ============================================================
# CYTHAN VECTOR
# ============================================================

def cythan_vector() -> dict:

    vector = blake3_256(
        b"CYTHAN|VECTOR|"
        + CHAIN_ID.encode()
        + b"|"
        + VECTOR_KEY
    )

    return {
        "vector": vector,
        "joaat": joaat(vector),
    }


# ============================================================
# CYTHANIZE
# ============================================================

def cythanize(
    payload: bytes,
    previous: bytes = b"\x00" * 32,
) -> dict:

    vector_data = cythan_vector()

    vector = vector_data["vector"]
    vector_joaat = vector_data["joaat"]

    joaat_bytes = vector_joaat.to_bytes(
        4,
        "big",
    )

    state = blake3_256(
        b"CYTHAN|STATE|"
        + payload
        + previous
        + vector
        + joaat_bytes
    )

    sha_state = double_sha256(
        b"CYTHAN|SHA256|"
        + state
    )

    scrypt_state = scrypt256(
        b"CYTHAN|SCRYPT|"
        + sha_state
    )

    commitment = blake3_256(
        b"CYTHAN|COMMITMENT|"
        + vector
        + joaat_bytes
        + state
        + sha_state
        + scrypt_state
    )

    return {
        "vector": vector.hex(),
        "joaat": f"{vector_joaat:08x}",
        "state": state.hex(),
        "sha256": sha_state.hex(),
        "scrypt": scrypt_state.hex(),
        "commitment": commitment.hex(),
    }


# ============================================================
# TRANSMOGRIFY
# ============================================================

def transmogrify(
    payload: bytes,
    previous: bytes = b"\x00" * 32,
) -> dict:

    first = cythanize(
        payload,
        previous,
    )

    transformed = canonical({
        "type": "CYTHAN-TRANSMOGRIFICATION",
        "network": NETWORK,
        "chain_id": CHAIN_ID,
        "input": payload.hex(),
        "cythan": first,
    })

    second = cythanize(
        transformed,
        bytes.fromhex(
            first["commitment"]
        ),
    )

    return {
        "type": "TRANSMOGRIFIED-CYTHAN",
        "input": payload.hex(),
        "first": first,
        "final": second,
    }


# ============================================================
# JOATT
# ============================================================

def joatt(
    payload: bytes,
    previous_state: bytes = b"\x00" * 32,
) -> dict:

    b3_state = blake3_256(
        b"JOATT|BLAKE3|"
        + CHAIN_ID.encode()
        + previous_state
        + payload
    )

    root = double_sha256(
        b"JOATT|ROOT|"
        + previous_state
        + b3_state
        + payload
    )

    pbkdf = pbkdf2_sha512(
        root,
        b"JOATT|PBKDF2|"
        + CHAIN_ID.encode(),
    )

    scrypt_state = scrypt256(
        pbkdf,
        salt=(
            b"JOATT|SCRYPT|"
            + CHAIN_ID.encode()
        ),
    )

    mixed = blake3_256(
        b"JOATT|MIX|"
        + b3_state
        + root
        + pbkdf
        + scrypt_state
    )

    checksum = blake3_256(
        b"JOATT|CHECKSUM|"
        + mixed
        + root
        + scrypt_state
    )[:4]

    identifier64 = blake3_256(
        b"JOATT|ID64|"
        + checksum
        + mixed
        + previous_state
    )[:8]

    adler = zlib.adler32(
        mixed
    ) & 0xffffffff

    state256 = blake3_256(
        b"JOATT|STATE256|"
        + b3_state
        + root
        + pbkdf
        + scrypt_state
        + mixed
        + checksum
        + identifier64
        + adler.to_bytes(4, "big")
    )

    return {
        "blake3": b3_state.hex(),
        "root": root.hex(),
        "pbkdf2": pbkdf.hex(),
        "scrypt": scrypt_state.hex(),
        "mix": mixed.hex(),
        "checksum": checksum.hex(),
        "identifier64": identifier64.hex(),
        "adler32": f"{adler:08x}",
        "state256": state256.hex(),
    }


# ============================================================
# BASE58
# ============================================================

def base58_encode(data: bytes) -> str:

    number = int.from_bytes(
        data,
        "big",
    )

    encoded = ""

    while number:

        number, remainder = divmod(
            number,
            58,
        )

        encoded = (
            BASE58_ALPHABET[remainder]
            + encoded
        )

    zeroes = (
        len(data)
        - len(data.lstrip(b"\x00"))
    )

    return (
        "1" * zeroes
        + encoded
    )


def base58_decode(value: str) -> bytes:

    number = 0

    for char in value:

        if char not in BASE58_ALPHABET:
            raise ValueError(
                "invalid Base58 character"
            )

        number = (
            number * 58
            + BASE58_ALPHABET.index(char)
        )

    if number:

        raw = number.to_bytes(
            (number.bit_length() + 7) // 8,
            "big",
        )

    else:

        raw = b""

    zeroes = (
        len(value)
        - len(value.lstrip("1"))
    )

    return (
        b"\x00" * zeroes
        + raw
    )


# ============================================================
# ADDRESS
# ============================================================

def address_checksum(
    payload: bytes,
) -> bytes:

    return blake3_256(
        b"CYTHAN|ADDRESS|"
        + payload
    )[:4]


def address_from_pubkey(
    pubkey: bytes,
) -> str:

    digest = hashlib.sha256(
        pubkey
    ).digest()

    ripemd = hashlib.new(
        "ripemd160"
    )

    ripemd.update(digest)

    key_hash = ripemd.digest()

    payload = (
        CYTHAN_ADDRESS_VERSION
        + key_hash
    )

    return base58_encode(
        payload
        + address_checksum(payload)
    )


def validate_address(
    address: str,
) -> bool:

    try:

        raw = base58_decode(address)

        if len(raw) != 25:
            return False

        payload = raw[:-4]
        checksum = raw[-4:]

        if payload[:1] != (
            CYTHAN_ADDRESS_VERSION
        ):
            return False

        return checksum == (
            address_checksum(payload)
        )

    except Exception:

        return False


# ============================================================
# TRANSACTION
# ============================================================

def transaction_id(
    transaction: dict,
) -> str:

    body = dict(transaction)

    body.pop("txid", None)

    return double_sha256(
        canonical(body)
    ).hex()


def make_transaction(
    sender: str,
    recipient: str,
    amount: int,
    timestamp: float | None = None,
) -> dict:

    if amount <= 0:
        raise ValueError(
            "amount must be positive"
        )

    if not validate_address(
        recipient
    ):
        raise ValueError(
            "invalid recipient address"
        )

    tx = {
        "sender": sender,
        "recipient": recipient,
        "amount": amount,
        "timestamp": (
            time.time()
            if timestamp is None
            else timestamp
        ),
    }

    tx["txid"] = transaction_id(tx)

    return tx


# ============================================================
# BLOCK
# ============================================================

@dataclass
class Block:

    height: int
    timestamp: int
    previous_hash: str
    transactions: list
    target: str
    cythan_commitment: str
    joatt_state: str
    joatt_identifier: str
    nonce: int = 0
    hash: str = ""

    def header(self) -> dict:

        return {
            "height": self.height,
            "timestamp": self.timestamp,
            "previous_hash": self.previous_hash,
            "transactions": self.transactions,
            "target": self.target,
            "cythan_commitment":
                self.cythan_commitment,
            "joatt_state":
                self.joatt_state,
            "joatt_identifier":
                self.joatt_identifier,
            "nonce": self.nonce,
        }

    def hash_bytes(self) -> bytes:

        header = canonical(
            self.header()
        )

        return scrypt256(
            header,
            salt=header,
        )

    def calculate_hash(self) -> str:
        return self.hash_bytes().hex()

    def mine(self) -> bool:

        target = int(
            self.target,
            16,
        )

        while RUNNING:

            digest = self.hash_bytes()

            value = int.from_bytes(
                digest,
                "big",
            )

            if value <= target:

                self.hash = digest.hex()

                return True

            self.nonce += 1

        return False


# ============================================================
# BLOCKCHAIN
# ============================================================

class CythanMainnet:

    def __init__(self):

        DATA_DIR.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.chain: list[Block] = []
        self.pending: list[dict] = []

        if CHAIN_FILE.exists():

            self.load()

            if not self.validate():
                raise RuntimeError(
                    "stored chain validation failed"
                )

            print("[CHAIN] mainnet loaded")

        else:

            self.create_genesis()

    @property
    def latest(self) -> Block:
        return self.chain[-1]

    # --------------------------------------------------------
    # DIFFICULTY
    # --------------------------------------------------------

    def current_target(self) -> int:

        if len(self.chain) <= 1:
            return INITIAL_TARGET

        if (
            len(self.chain) - 1
            < DIFFICULTY_WINDOW
        ):
            return int(
                self.latest.target,
                16,
            )

        window = self.chain[
            -DIFFICULTY_WINDOW:
        ]

        actual = (
            window[-1].timestamp
            - window[0].timestamp
        )

        expected = (
            TARGET_BLOCK_TIME
            * (DIFFICULTY_WINDOW - 1)
        )

        actual = max(1, actual)

        ratio = actual / expected

        ratio = max(
            0.25,
            min(4.0, ratio),
        )

        old_target = int(
            self.latest.target,
            16,
        )

        new_target = int(
            old_target * ratio
        )

        return max(
            1,
            min(
                MAX_TARGET,
                new_target,
            ),
        )

    # --------------------------------------------------------
    # REWARD
    # --------------------------------------------------------

    def block_reward(
        self,
        height: int,
    ) -> int:

        halvings = (
            height // HALVING_INTERVAL
        )

        if halvings >= 63:
            return 0

        return (
            INITIAL_REWARD
            >> halvings
        )

    # --------------------------------------------------------
    # GENESIS
    # --------------------------------------------------------

    def create_genesis(self):

        payload = canonical({
            "network": NETWORK,
            "version": VERSION,
            "chain_id": CHAIN_ID,
            "message":
                "CYTHAN MAINNET GENESIS",
            "timestamp": 0,
            "supply": 0,
            "consensus": "SCRYPT",
        })

        cythan = cythanize(payload)

        transformed = transmogrify(
            payload,
            bytes.fromhex(
                cythan["commitment"]
            ),
        )

        state = joatt(
            canonical(transformed)
        )

        block = Block(
            height=0,
            timestamp=0,
            previous_hash="00" * 32,
            transactions=[{
                "type": "GENESIS",
                "network": NETWORK,
                "chain_id": CHAIN_ID,
                "message":
                    "CYTHAN MAINNET GENESIS",
            }],
            target=f"{INITIAL_TARGET:064x}",
            cythan_commitment=(
                transformed["final"]["commitment"]
            ),
            joatt_state=state["state256"],
            joatt_identifier=state["identifier64"],
        )

        block.hash = block.calculate_hash()

        self.chain = [block]

        self.save()
        self.save_state(state)

        print("[GENESIS]", block.hash)

    # --------------------------------------------------------
    # TRANSACTIONS
    # --------------------------------------------------------

    def add_transaction(
        self,
        sender: str,
        recipient: str,
        amount: int,
    ) -> dict:

        tx = make_transaction(
            sender,
            recipient,
            amount,
        )

        self.pending.append(tx)

        return tx

    # --------------------------------------------------------
    # BALANCE
    # --------------------------------------------------------

    def balance(
        self,
        address: str,
    ) -> int:

        total = 0

        for block in self.chain:

            for tx in block.transactions:

                if tx.get("type") == "MINING_REWARD":

                    if (
                        tx.get("recipient")
                        == address
                    ):
                        total += tx["amount"]

                    continue

                if tx.get("sender") == address:
                    total -= tx["amount"]

                if tx.get("recipient") == address:
                    total += tx["amount"]

        return total

    # --------------------------------------------------------
    # TRANSACTION VALIDATION
    # --------------------------------------------------------

    def validate_transactions(
        self,
        transactions: list,
        height: int,
    ) -> bool:

        reward_count = 0

        for tx in transactions:

            if tx.get("type") == "MINING_REWARD":

                reward_count += 1

                if reward_count > 1:
                    return False

                if tx.get("sender") != NETWORK:
                    return False

                if tx.get("amount") != (
                    self.block_reward(height)
                ):
                    return False

                if not isinstance(
                    tx.get("recipient"),
                    str,
                ):
                    return False

                continue

            sender = tx.get("sender")
            recipient = tx.get("recipient")
            amount = tx.get("amount")

            if not isinstance(sender, str):
                return False

            if not isinstance(recipient, str):
                return False

            if not validate_address(recipient):
                return False

            if not isinstance(amount, int):
                return False

            if amount <= 0:
                return False

        return True

    # --------------------------------------------------------
    # STATE
    # --------------------------------------------------------

    def build_state(
        self,
        transactions: list,
    ):

        previous_commitment = bytes.fromhex(
            self.latest.cythan_commitment
        )

        previous_state = bytes.fromhex(
            self.latest.joatt_state
        )

        payload = canonical({
            "height": len(self.chain),
            "previous_hash": self.latest.hash,
            "transactions": transactions,
            "network": NETWORK,
            "chain_id": CHAIN_ID,
        })

        first = cythanize(
            payload,
            previous_commitment,
        )

        transformed = transmogrify(
            payload,
            bytes.fromhex(
                first["commitment"]
            ),
        )

        state_payload = canonical({
            "transformed": transformed,
            "previous_hash": self.latest.hash,
            "height": len(self.chain),
        })

        state = joatt(
            state_payload,
            previous_state,
        )

        return transformed["final"], state

    # --------------------------------------------------------
    # MINE
    # --------------------------------------------------------

    def mine_block(self) -> bool:

        height = len(self.chain)

        reward = self.block_reward(height)

        transactions = list(self.pending)

        transactions.append({
            "type": "MINING_REWARD",
            "sender": NETWORK,
            "recipient": MINER_ADDRESS,
            "amount": reward,
            "timestamp": int(time.time()),
        })

        if not self.validate_transactions(
            transactions,
            height,
        ):
            raise RuntimeError(
                "invalid transaction set"
            )

        cythan, state = self.build_state(
            transactions
        )

        target = self.current_target()

        block = Block(
            height=height,
            timestamp=int(time.time()),
            previous_hash=self.latest.hash,
            transactions=transactions,
            target=f"{target:064x}",
            cythan_commitment=cythan["commitment"],
            joatt_state=state["state256"],
            joatt_identifier=state["identifier64"],
        )

        print()
        print(f"[MINING] height={height}")
        print(f"[TARGET] {block.target}")
        print(f"[REWARD] {reward}")

        started = time.monotonic()

        if not block.mine():
            return False

        elapsed = (
            time.monotonic()
            - started
        )

        self.chain.append(block)
        self.pending.clear()

        self.save()
        self.save_state(state)

        print(f"[BLOCK] {block.height}")
        print(f"[NONCE] {block.nonce}")
        print(f"[TIME] {elapsed:.3f}s")
        print(f"[HASH] {block.hash}")
        print(
            f"[CYTHAN] "
            f"{block.cythan_commitment}"
        )
        print(
            f"[JOATT-ID64] "
            f"{block.joatt_identifier}"
        )

        return True

    # --------------------------------------------------------
    # VALIDATE CHAIN
    # --------------------------------------------------------

    def validate(self) -> bool:

        if not self.chain:
            return False

        genesis = self.chain[0]

        if genesis.height != 0:
            return False

        if genesis.previous_hash != "00" * 32:
            return False

        if genesis.hash != genesis.calculate_hash():
            return False

        for index in range(1, len(self.chain)):

            current = self.chain[index]
            previous = self.chain[index - 1]

            if current.height != index:
                return False

            if current.previous_hash != previous.hash:
                return False

            if current.hash != current.calculate_hash():
                return False

            value = int(current.hash, 16)
            target = int(current.target, 16)

            if value > target:
                return False

            if not self.validate_transactions(
                current.transactions,
                current.height,
            ):
                return False

            if len(current.cythan_commitment) != 64:
                return False

            if len(current.joatt_state) != 64:
                return False

            if len(current.joatt_identifier) != 16:
                return False

        return True

    # --------------------------------------------------------
    # SAVE
    # --------------------------------------------------------

    def save(self):

        data = {
            "network": NETWORK,
            "version": VERSION,
            "chain_id": CHAIN_ID,
            "protocol": P2P_PROTOCOL,
            "target_block_time":
                TARGET_BLOCK_TIME,
            "block_interval":
                BLOCK_INTERVAL,
            "difficulty_window":
                DIFFICULTY_WINDOW,
            "initial_reward":
                INITIAL_REWARD,
            "halving_interval":
                HALVING_INTERVAL,
            "max_money":
                MAX_MONEY,
            "chain": [
                asdict(block)
                for block in self.chain
            ],
        }

        temporary = CHAIN_FILE.with_suffix(".tmp")

        temporary.write_text(
            json.dumps(
                data,
                indent=2,
            ),
            encoding="utf-8",
        )

        temporary.replace(CHAIN_FILE)

    # --------------------------------------------------------
    # SAVE STATE
    # --------------------------------------------------------

    def save_state(self, state: dict):

        data = {
            "network": NETWORK,
            "chain_id": CHAIN_ID,
            "timestamp": time.time(),
            "state": state,
        }

        temporary = STATE_FILE.with_suffix(".tmp")

        temporary.write_text(
            json.dumps(
                data,
                indent=2,
            ),
            encoding="utf-8",
        )

        temporary.replace(STATE_FILE)

    # --------------------------------------------------------
    # LOAD
    # --------------------------------------------------------

    def load(self):

        data = json.loads(
            CHAIN_FILE.read_text(
                encoding="utf-8"
            )
        )

        if data.get("network") != NETWORK:
            raise RuntimeError(
                "network mismatch"
            )

        if data.get("chain_id") != CHAIN_ID:
            raise RuntimeError(
                "chain ID mismatch"
            )

        self.chain = [
            Block(**block)
            for block in data["chain"]
        ]


# ============================================================
# AUTOMATED BLOCK SCHEDULER
# ============================================================

def wait_until_next_block(
    block_start: float,
) -> None:

    deadline = (
        block_start
        + BLOCK_INTERVAL
    )

    while RUNNING:

        remaining = (
            deadline
            - time.monotonic()
        )

        if remaining <= 0:
            return

        time.sleep(
            min(1.0, remaining)
        )


# ============================================================
# P2P
# ============================================================

async def send_json(
    writer,
    data,
):

    writer.write(
        (
            json.dumps(
                data,
                separators=(",", ":"),
            )
            + "\n"
        ).encode()
    )

    await writer.drain()


async def handle_peer(
    reader,
    writer,
    chain: CythanMainnet,
):

    peer = writer.get_extra_info("peername")

    print(f"[P2P] connected {peer}")

    try:

        while RUNNING:

            line = await reader.readline()

            if not line:
                break

            try:

                request = json.loads(
                    line.decode()
                )

            except Exception:

                await send_json(
                    writer,
                    {
                        "ok": False,
                        "error": "invalid JSON",
                    },
                )

                continue

            command = str(
                request.get(
                    "command",
                    "",
                )
            ).upper()

            if command == "PING":

                await send_json(
                    writer,
                    {
                        "ok": True,
                        "response": "PONG",
                    },
                )

            elif command == "STATUS":

                await send_json(
                    writer,
                    {
                        "ok": True,
                        "network": NETWORK,
                        "version": VERSION,
                        "chain_id": CHAIN_ID,
                        "protocol": P2P_PROTOCOL,
                        "height":
                            len(chain.chain) - 1,
                        "target":
                            f"{chain.current_target():064x}",
                        "reward":
                            chain.block_reward(
                                len(chain.chain)
                            ),
                        "block_time":
                            TARGET_BLOCK_TIME,
                        "block_interval":
                            BLOCK_INTERVAL,
                        "pow": "SCRYPT",
                        "state":
                            "BLAKE3-256/JOATT",
                    },
                )

            elif command == "GET_BLOCK":

                index = request.get("height")

                if not isinstance(index, int):
                    await send_json(
                        writer,
                        {
                            "ok": False,
                            "error":
                                "invalid height",
                        },
                    )
                    continue

                if not (
                    0 <= index < len(chain.chain)
                ):
                    await send_json(
                        writer,
                        {
                            "ok": False,
                            "error":
                                "block not found",
                        },
                    )
                    continue

                await send_json(
                    writer,
                    {
                        "ok": True,
                        "block":
                            asdict(
                                chain.chain[index]
                            ),
                    },
                )

            elif command == "BALANCE":

                address = request.get("address")

                await send_json(
                    writer,
                    {
                        "ok": True,
                        "address": address,
                        "balance":
                            chain.balance(
                                address
                            )
                            if isinstance(
                                address,
                                str,
                            )
                            else 0,
                    },
                )

            elif command == "VALIDATE_ADDRESS":

                address = request.get("address")

                await send_json(
                    writer,
                    {
                        "ok": True,
                        "valid":
                            isinstance(
                                address,
                                str,
                            )
                            and validate_address(
                                address
                            ),
                    },
                )

            else:

                await send_json(
                    writer,
                    {
                        "ok": False,
                        "error":
                            "unknown command",
                    },
                )

    except (
        ConnectionResetError,
        BrokenPipeError,
    ):
        pass

    finally:

        writer.close()

        try:
            await writer.wait_closed()
        except Exception:
            pass

        print(f"[P2P] disconnected {peer}")


async def p2p_server(
    chain: CythanMainnet,
):

    server = await asyncio.start_server(
        lambda reader, writer:
            handle_peer(
                reader,
                writer,
                chain,
            ),
        P2P_HOST,
        P2P_PORT,
    )

    print(
        f"[P2P] listening "
        f"{P2P_HOST}:{P2P_PORT}"
    )

    async with server:
        await server.serve_forever()


def start_p2p(
    chain: CythanMainnet,
):

    try:

        asyncio.run(
            p2p_server(chain)
        )

    except OSError as error:

        print(
            "[P2P] stopped:",
            error,
        )


# ============================================================
# SHUTDOWN
# ============================================================

def shutdown(
    signum,
    frame,
):

    global RUNNING

    print("\n[SHUTDOWN] requested")

    RUNNING = False


signal.signal(
    signal.SIGINT,
    shutdown,
)

signal.signal(
    signal.SIGTERM,
    shutdown,
)


# ============================================================
# AUTOMATION
# ============================================================

def automate():

    chain = CythanMainnet()

    p2p_thread = threading.Thread(
        target=start_p2p,
        args=(chain,),
        daemon=True,
    )

    p2p_thread.start()

    vector = cythan_vector()

    print()
    print("=" * 72)
    print("                 CYTHAN MAINNET")
    print("=" * 72)

    print(f"Network           : {NETWORK}")
    print(f"Version           : {VERSION}")
    print(f"Chain ID          : {CHAIN_ID}")
    print(f"Protocol          : {P2P_PROTOCOL}")
    print("PoW               : Scrypt")

    print(
        f"Scrypt            : "
        f"N={SCRYPT_N}, "
        f"r={SCRYPT_R}, "
        f"p={SCRYPT_P}"
    )

    print(
        f"Target block time : "
        f"{TARGET_BLOCK_TIME}s"
    )

    print(
        f"Block interval    : "
        f"{BLOCK_INTERVAL}s"
    )

    print(
        f"Difficulty window : "
        f"{DIFFICULTY_WINDOW}"
    )

    print(
        f"Initial reward    : "
        f"{INITIAL_REWARD}"
    )

    print(
        f"Halving interval  : "
        f"{HALVING_INTERVAL}"
    )

    print(
        f"Maximum supply    : "
        f"{MAX_MONEY}"
    )

    print(
        f"Miner address     : "
        f"{MINER_ADDRESS}"
    )

    print(
        f"P2P               : "
        f"{P2P_HOST}:{P2P_PORT}"
    )

    print(
        f"Chain file        : "
        f"{CHAIN_FILE}"
    )

    print(
        f"Vector            : "
        f"{vector['vector'].hex()}"
    )

    print(
        f"JOAAT             : "
        f"{vector['joaat']:08x}"
    )

    print("=" * 72)

    # --------------------------------------------------------
    # MAIN AUTOMATED LOOP
    # --------------------------------------------------------

    while RUNNING:

        try:

            if not chain.validate():

                raise RuntimeError(
                    "CHAIN VALIDATION FAILED"
                )

            height = (
                len(chain.chain) - 1
            )

            print(
                f"\n[VALID] height={height}"
            )

            # Measure the complete block cycle.
            block_start = time.monotonic()

            success = chain.mine_block()

            if not success:

                if RUNNING:
                    raise RuntimeError(
                        "MINING STOPPED"
                    )

                break

            if not chain.validate():

                raise RuntimeError(
                    "POST-MINING "
                    "VALIDATION FAILED"
                )

            elapsed = (
                time.monotonic()
                - block_start
            )

            print(
                f"[VALID] post-mining "
                f"height="
                f"{len(chain.chain) - 1}"
            )

            print(
                f"[INTERVAL] "
                f"cycle={elapsed:.3f}s "
                f"target="
                f"{BLOCK_INTERVAL}s"
            )

            # Wait only for the remaining
            # portion of the block interval.
            wait_until_next_block(
                block_start
            )

        except KeyboardInterrupt:

            break

        except Exception as error:

            print(
                "[ERROR]",
                error,
            )

            # Prevent an error loop from
            # consuming the CPU.
            for _ in range(5):

                if not RUNNING:
                    break

                time.sleep(1)

    chain.save()

    print()
    print("=" * 72)
    print("CYTHAN MAINNET STOPPED")
    print(
        f"Final height: "
        f"{len(chain.chain) - 1}"
    )
    print("=" * 72)


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":
    automate()