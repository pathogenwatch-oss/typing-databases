import json
import logging
import sys
from pathlib import Path
from typing import Annotated, Any, Optional

import typer

from download_schemes import downloaders
from download_schemes.keycache import KeyCache

app = typer.Typer(pretty_exceptions_show_locals=False, pretty_exceptions_short=False)


def setup_logging(log_level: str):
    numeric_level = getattr(logging, log_level.upper(), None)
    if not isinstance(numeric_level, int):
        raise ValueError(f"Invalid log level: {log_level}")
    logging.basicConfig(
        level=numeric_level, format="%(asctime)s - %(levelname)s - %(message)s"
    )
    logging.debug(f"Logging set up {logging.getLevelName(logging.getLogger().level)}")


@app.command()
def main(
    only: Annotated[
        Optional[list[str]],
        typer.Option(
            "-s",
            "--scheme",
            help="Filter schemes by 'shortname'.",
        ),
    ] = None,
    scheme_type: Annotated[
        str,
        typer.Option(
            "--type",
            "-t",
            help="Filter schemes by 'type', e.g. 'mlst'",
        )
    ] = None,
    config_dir: Annotated[
        Path,
        typer.Option(
            "-C",
            "--config-dir",
            help="Path to the config directory containing the `schemes.json` and `host_config.json` files",
            exists=True,
            file_okay=False,
            dir_okay=True,
        ),
    ] = Path("config"),
    schemes_file_name: Annotated[
        str,
        typer.Option(
            "-F",
            "--schemes-file-name",
            help="Name of the JSON file containing the schemes. Needs to be placed in the config directory.",
        )
    ] = "schemes.json",
    secrets_file: Annotated[
        Path,
        typer.Option(
            "-S",
            "--secrets-file",
            help="Path to the secrets file containing (at least) the user credentials and consumer key+secret",
            file_okay=True,
            dir_okay=False,
        ),
    ] = Path("secrets.json"),
    secrets_cache_file: Annotated[
        Path,
        typer.Option(
            "-C",
            "--secrets-cache-file",
            help="Path to the secrets cache file (default: secrets_cache.json)",
            file_okay=True,
            dir_okay=False,
        ),
    ] = Path("secrets_cache.json"),
    output_dir: Annotated[
        Path,
        typer.Option(
            "-o",
            "--output-dir",
            help="Path to the output directory",
            file_okay=False,
            dir_okay=True,
        ),
    ] = Path("."),
    output_schemes_file: Annotated[
        Path,
        typer.Option(
            "-f",
            "--output-schemes-file",
            help="Path to the output schemes.json file",
            file_okay=True,
            dir_okay=False,
        ),
    ] = Path("selected_schemes.json"),
    log_level: Annotated[
        str,
        typer.Option(
            "-l",
            "--log-level",
            help="Set the logging level",
            case_sensitive=False,
        ),
    ] = "INFO",
    fail_on_error: Annotated[
        bool,
        typer.Option(
            "--fail-on-error",
            help="Exit with a non-zero status if any selected scheme fails.",
        ),
    ] = False,
) -> None:
    setup_logging(log_level)

    schemes_file = config_dir / schemes_file_name

    with open(schemes_file, "r") as f:
        logging.debug(f"Loading schemes from {schemes_file} into {output_dir}...")
        schemes: list[dict[str, Any]] = json.load(f)["schemes"]

    if only:
        logging.info(f"Only downloading schemes with shortnames: {', '.join(only)}")
        schemes = [
            scheme
            for scheme in schemes
            if any(wanted_scheme == scheme["shortname"] for wanted_scheme in only)
        ]

    if scheme_type:
        logging.info(f"Only downloading schemes of type: {scheme_type}")
        schemes = [scheme for scheme in schemes if scheme["type"] == scheme_type]

    keycache = KeyCache(
        secrets_file=secrets_file,
        host_config_file=config_dir / "host_config.json",
        cache_file=secrets_cache_file,
    )

    logging.debug(f"Key Cache: {keycache}")
    logging.info(f"Downloading {len(schemes)} schemes")
    failed_schemes = download_schemes(output_dir, schemes, keycache, output_schemes_file)
    if fail_on_error and failed_schemes:
        raise typer.Exit(code=1)


def download_scheme(
    metadata: dict[str, Any],
    output_dir: Path,
    keycache: KeyCache,
) -> tuple[str, str]:
    downloader = downloaders.initialise(metadata, keycache)
    logging.debug("Downloader initialised.")
    download_path, timestamp = downloader.download(output_dir)
    logging.debug(f"Downloaded {metadata['shortname']} to {download_path}")
    return str(download_path), timestamp


def download_schemes(
    output_dir: Path,
    schemes: list[dict[str, Any]],
    keycache: KeyCache,
    output_schemes_file: Path,
) -> list[dict[str, Any]]:
    host_names: dict[str, str] = {"pubmlst": "PubMLST", "pasteur": "Pasteur"}
    output_dir.mkdir(parents=True, exist_ok=True)
    for scheme in schemes:
        logging.info(f"Downloading {scheme['shortname']}")
        host: str = scheme.get("host", "")
        if host in host_names and not keycache.can_authenticate(host):
            logging.warning(
                f"Downloading {scheme['shortname']} from {host_names[host]} without "
                "authentication. This scheme will only include public, "
                "redistributable records."
            )
        try:
            download_path, timestamp = download_scheme(scheme, output_dir, keycache)
            scheme["db_path"] = download_path
            scheme["last_updated"] = timestamp
        except Exception as e:
            logging.error(f"Error downloading {scheme['shortname']}: {str(e)}")
            scheme["status"] = "failed"

    failed_schemes = [scheme for scheme in schemes if scheme.get("status","") == "failed"]
    successful_schemes = [scheme for scheme in schemes if scheme.get("status", "") != "failed"]
    with open(output_schemes_file, "w") as f_out:
        json.dump({"schemes": successful_schemes}, f_out)
        logging.debug(json.dumps({"schemes": schemes}))
    print(json.dumps({"Failed schemes": failed_schemes}), file=sys.stderr)
    return failed_schemes


def read_access_keys(key_file: Path) -> dict[str, tuple[str, str]]:
    if key_file is None or not key_file.exists():
        return {}
    with open(key_file, "r") as f:
        return json.load(f)


def read_consumer_keys(consumer_key_file: Path):
    if consumer_key_file is None or not consumer_key_file.exists():
        return {}
    with open(consumer_key_file, "r") as f:
        return json.load(f)


if __name__ == "__main__":
    app()
