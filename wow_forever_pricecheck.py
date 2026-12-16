"""Send webhook alerts for a WoW Forever auction house."""

import argparse
import json
import os
from pathlib import Path
import time

import requests

from constants import SADDLEBAG_REQUEST_HEADERS, URL_BASE


POLL_SECONDS = 300


def api_request(path, payload):
    response = requests.post(
        f"{URL_BASE}/wow/forever/{path}",
        headers=SADDLEBAG_REQUEST_HEADERS,
        json=payload,
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def send_alerts(webhook, market, matches):
    for start in range(0, len(matches), 10):
        fields = [
            {
                "name": match["item_name"],
                "value": (
                    f"[Item data]({match['link']})\n"
                    f"{match['ah_price']:.4f}g "
                    f"({match['desired_state']} {match['user_price']:.4f}g)"
                ),
            }
            for match in matches[start : start + 10]
        ]
        response = requests.post(
            webhook,
            json={
                "allowed_mentions": {"parse": []},
                "embeds": [
                    {
                        "title": "WoW Forever Price Alerts",
                        "description": f"{market[0]} · Auction house {market[1]}",
                        "fields": fields,
                    }
                ],
            },
            timeout=30,
        )
        response.raise_for_status()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "config", type=Path, help="JSON from the Forever price alert page"
    )
    args = parser.parse_args()

    webhook = os.environ.get("WOW_FOREVER_WEBHOOK_URL")
    consent = os.environ.get("WOW_DISCORD_CONSENT")
    if not webhook or not consent:
        parser.error("Set WOW_FOREVER_WEBHOOK_URL and WOW_DISCORD_CONSENT first")

    try:
        config = json.loads(args.config.read_text(encoding="utf-8"))
        if not isinstance(config, dict) or set(config) != {
            "region",
            "auctionHouseId",
            "user_auctions",
        }:
            raise ValueError("Expected region, auctionHouseId, and user_auctions")
        market = (
            "NA" if config["region"] == "US" else config["region"],
            config["auctionHouseId"],
        )
        if market[0] not in ("NA", "EU") or type(market[1]) is not int:
            raise ValueError(
                "Select a Forever region and auction house in the generator"
            )
    except (OSError, ValueError) as error:
        parser.error(str(error))

    processed = {}
    while True:
        try:
            timers = api_request("uploadtimers", {})["data"]
            current = {
                row["feedType"]: row["lastPublishedUnix"]
                for row in timers
                if (row["region"], row["auctionHouseID"]) == market
                and row["lastPublishedUnix"]
            }
            changed = {
                feed for feed, stamp in current.items() if processed.get(feed) != stamp
            }
            if changed:
                result = api_request(
                    "pricecheck", {**config, "discord_consent": consent}
                )
                matches = [
                    match
                    for match in result["matching"]
                    if match["feedType"] in changed
                ]
                send_alerts(webhook, market, matches)
                processed = current
        except requests.HTTPError as error:
            status = error.response.status_code
            if status == 400 and error.response.url.startswith(URL_BASE):
                parser.error(
                    "The API rejected the alert configuration or consent string"
                )
            print(
                f"Request failed (HTTP {status}). Retrying in five minutes.", flush=True
            )
        except (requests.RequestException, KeyError, ValueError, TypeError):
            print(
                "Could not check or deliver alerts. Retrying in five minutes.",
                flush=True,
            )
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
