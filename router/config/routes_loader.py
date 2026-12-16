import logging
import sys
from pathlib import Path
from typing import Dict, Any, List
from urllib.parse import parse_qsl, urlsplit

import yaml


BASE_DIR = Path(__file__).resolve().parent.parent
ROUTES_FILE = BASE_DIR / 'routes.yml'
logger = logging.getLogger(__name__)


def _load_allowed_params(dest_name: str, route_config: Dict[str, Any]) -> List[str]:
    """
    Return the query parameters callers may set on a route, exiting if misconfigured.
    """
    allowed_params = route_config.get('allowed_params')
    if allowed_params is None:
        return []

    if not isinstance(allowed_params, list) or not all(isinstance(name, str) for name in allowed_params):
        logger.error('Route "%s" field "allowed_params" must be a list of strings', dest_name)
        sys.exit(1)

    # Caller values are appended to the URL, so a value already there would come
    # first and win in frameworks that read the first match, such as Flask.
    url_params = {name for name, _ in parse_qsl(urlsplit(route_config['url']).query, keep_blank_values=True)}
    conflicts = sorted(url_params & set(allowed_params))
    if conflicts:
        logger.error('Route "%s" sets allowed params in its "url": %s', dest_name, ', '.join(conflicts))
        sys.exit(1)

    return allowed_params


def load_routes() -> Dict[str, Dict[str, Any]]:
    """
    Load and validate destination routes from the YAML configuration file.
    """
    try:
        with ROUTES_FILE.open('r') as f:
            config = yaml.safe_load(f)

        if not config or 'destinations' not in config:
            logger.error('Invalid routes file: missing "destinations" key')
            sys.exit(1)

        routes = config['destinations']

        for dest_name, route_config in routes.items():
            if 'url' not in route_config:
                logger.error('Route "%s" missing required "url" field', dest_name)
                sys.exit(1)

            route_config.setdefault('method', 'POST')
            route_config.setdefault('timeout_seconds', 25)
            route_config.setdefault('auth_env', None)
            route_config['allowed_params'] = _load_allowed_params(dest_name, route_config)

        logger.info('Loaded %d routes from %s', len(routes), ROUTES_FILE)
        return routes

    except FileNotFoundError:
        logger.error('Routes file not found: %s', ROUTES_FILE)
        sys.exit(1)
    except yaml.YAMLError as exc:
        logger.error('Invalid YAML in routes file: %s', exc)
        sys.exit(1)
    except Exception as exc:  # noqa: BLE001
        logger.error('Failed to load routes: %s', exc)
        sys.exit(1)
