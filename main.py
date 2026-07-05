"""
SDVX Asphyxia to Kamaitachi Converter

Designed for the plugin at https://github.com/22vv0/asphyxia_plugins

This script reads SDVX score data from an Asphyxia database file and converts it
to the JSON format expected by Kamaitachi.
"""

import json
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional

# Meta information for the final output
META = {
    "game": "sdvx",
    "playtype": "Single",
    "service": "Asphyxia"
}

# Configuration constants
DATABASE_PATH = "sdvx@asphyxia.db"
MUSIC_DB_PATH = "music_db.json"
ASPHYXIA_PROFILE_ID = "ACA11374C2D83E9A"
PRESERVE_FAILS = True
OUTPUT_FILE = "output.json"

# Mapping of plugin clear type to Tachi lamp.
#
# The plugin stores clear ids in different numberings depending on the version.
# - version 6 (Exceed Gear): 4=UC, 5=PUC, 6=MAXXIVE
# - version 7 (Nabla):       4=MAXXIVE, 5=UC, 6=PUC
#
# Nabla has them renumbered to match reality.
CLEAR_TYPE_MAP_BY_VERSION = {
    6: {
        1: "FAILED",
        2: "CLEAR",
        3: "EXCESSIVE CLEAR",
        4: "ULTIMATE CHAIN",
        5: "PERFECT ULTIMATE CHAIN",
        6: "MAXXIVE CLEAR",
    },
    7: {
        1: "FAILED",
        2: "CLEAR",
        3: "EXCESSIVE CLEAR",
        4: "MAXXIVE CLEAR",
        5: "ULTIMATE CHAIN",
        6: "PERFECT ULTIMATE CHAIN",
    },
}

# Mapping of plugin chart type to Tachi difficulty.
BASE_DIFFICULTY_MAP = {
    0: "NOV",
    1: "ADV",
    2: "EXH",
    4: "MXM",
    5: "ULT"
}

# Mapping of a song's inf_ver to the specific INF variant difficulty.
INF_VER_MAP = {
    2: "INF",
    3: "GRV",
    4: "HVN",
    5: "VVD",
    6: "XCD",
    7: "NBL"
}

# Plugin chart type for the infinite slot.
INFINITE_TYPE = 3

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


def load_plays_database(db_path: Path) -> List[Dict]:
    """Load score database from file."""
    try:
        with db_path.open("r", encoding="utf-8") as db_file:
            data_points = [json.loads(line) for line in db_file]
            plays = [play for play in data_points if play.get("collection", None) == "music"]

        return plays
    except json.JSONDecodeError:
        logger.warning("Invalid JSON format in database file")
        raise
    except Exception as e:
        logger.error(f"Error loading database: {e}")
        raise


def load_music_db(music_db_path: Path) -> Dict[str, int]:
    """Build a {song id -> inf_ver} map from the SDVX music database."""
    try:
        with music_db_path.open("r", encoding="utf-8") as music_db_file:
            music_db = json.load(music_db_file)
    except FileNotFoundError:
        logger.error(f"Music database not found at {music_db_path}."
                     f"It is required to resolve INF difficulties.")
        raise
    except json.JSONDecodeError:
        logger.error(f"Invalid JSON in music database file {music_db_path}")
        raise

    inf_ver_by_mid: Dict[str, int] = {}
    for song in music_db.get("mdb", {}).get("music", []):
        song_id = str(song.get("id"))
        try:
            inf_ver = int(song.get("info", {}).get("inf_ver", 0))
        except (TypeError, ValueError):
            inf_ver = 0
        inf_ver_by_mid[song_id] = inf_ver

    logger.info(f"Loaded inf_ver for {len(inf_ver_by_mid)} songs from music database")
    return inf_ver_by_mid


def resolve_difficulty(difficulty_type: int, song_id: str,
                       inf_ver_by_mid: Dict[str, int]) -> Optional[str]:
    """Resolve a plugin chart type into a Tachi difficulty string.

    Returns None if the chart cannot be mapped.
    """
    if difficulty_type != INFINITE_TYPE:
        difficulty = BASE_DIFFICULTY_MAP.get(difficulty_type)
        if difficulty is None:
            logger.warning(f"Unknown chart type {difficulty_type} for song {song_id}, skipping")
        return difficulty

    # Infinite slot, sp resolve the specific variant via the song's inf_ver.
    inf_ver = inf_ver_by_mid.get(song_id)
    if inf_ver is None:
        logger.warning(f"Song {song_id} (type {difficulty_type}, infinite) not found in "
                       "music database; cannot resolve infinite variant, skipping")
        return None

    difficulty = INF_VER_MAP.get(inf_ver)
    if difficulty is None:
        logger.warning(f"Song {song_id} has no resolvable infinite variant "
                       f"(inf_ver={inf_ver}), skipping")
    return difficulty


def filter_user_scores(scores: List[Dict[str, Any]], profile_id: str) -> List[Dict[str, Any]]:
    """Filter scores to find the specified user's scores."""
    scores = [
        point for point in scores
        if point.get("__refid") == profile_id and point.get("__s") == "plugins_profile"
    ]

    logger.info(f"Found {len(scores)} scores for user {profile_id}")
    return scores


def convert_play(play: Dict, inf_ver_by_mid: Dict[str, int]) -> Optional[Dict]:
    """Convert a play from the database to Tachi batch-manual format."""
    try:
        score = int(play["score"])
        exscore = int(play["exscore"]) if play.get("exscore", 0) > 0 else None
        song_id = str(play["mid"])
        time_achieved = int(play["createdAt"]["$$date"])

        # Clear type. The numbering depends on the game version.
        version = play.get("version")
        clear_map = CLEAR_TYPE_MAP_BY_VERSION.get(version)
        if clear_map is None:
            logger.warning(f"Unknown game version {version} for song {song_id}. Cannot map clear type, skipping.")
            return None
        clear_type = play["clear"]
        if clear_type not in clear_map:
            logger.warning(f"Unknown clear type {clear_type} (version {version}) for song {song_id}, skipping")
            return None
        lamp = clear_map[clear_type]

        # Chart difficulty
        difficulty = resolve_difficulty(play["type"], song_id, inf_ver_by_mid)
        if difficulty is None:
            return None

        # Build output
        output = {
            "matchType": "sdvxInGameID",
            "identifier": song_id,
            "score": score,
            "lamp": lamp,
            "difficulty": difficulty,
            "timeAchieved": time_achieved
        }

        # EX SCORE might not be present depending on settings and version
        if exscore is not None and exscore > 0:
            output["optional"] = {}
            output["optional"]["exScore"] = int(exscore)

        return output
    except Exception as e:
        logger.error(f"Error converting play: {e}")
        return None


def save_results(results: Dict[str, Any], output_path: Path) -> None:
    """Save converted file to JSON."""
    try:
        with output_path.open("w", encoding="utf-8") as output_file:
            json.dump(results, output_file, indent=None)

        logger.info(f"File {output_path} saved")
    except Exception as e:
        logger.error(f"Error saving results: {e}")


def main():
    logger.info("Config:")
    logger.info(f"DATABASE_PATH: {DATABASE_PATH}")
    logger.info(f"MUSIC_DB_PATH: {MUSIC_DB_PATH}")
    logger.info(f"OUTPUT_FILE: {OUTPUT_FILE}")
    logger.info(f"ASPHYXIA_PROFILE_ID: {ASPHYXIA_PROFILE_ID}")
    logger.info(f"PRESERVE_FAILS: {PRESERVE_FAILS}")

    logger.info("Starting scores conversion")
    data_points = load_plays_database(Path(DATABASE_PATH))
    inf_ver_by_mid = load_music_db(Path(MUSIC_DB_PATH))

    # Filter selected user's scores
    plays_for_user = filter_user_scores(data_points, ASPHYXIA_PROFILE_ID)

    # Convert each score
    score_results = []
    for play in plays_for_user:
        score_info = convert_play(play, inf_ver_by_mid)
        if score_info:
            # Filter out fails
            if PRESERVE_FAILS or score_info["lamp"] != "FAILED":
                score_results.append(score_info)

    logger.info(f"Conversion resulted in {len(score_results)} valid scores")

    # Final result
    result = {
        "meta": META,
        "scores": score_results
    }

    # Write output to file
    save_results(result, Path(OUTPUT_FILE))

    logger.info(f"Scores conversion complete")


if __name__ == "__main__":
    main()
