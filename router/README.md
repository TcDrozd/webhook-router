# Router Service Deployment Runbook

## Overview
This runbook covers deploying only the Router service from the webhook-router system. The Router service receives webhooks from the Edge service (or directly if bypassing Edge), validates authentication, and forwards requests to configured internal services.

## Prerequisites
- Docker with the Compose plugin (`docker compose`)
- Access to internal services that the router will forward to
- Network connectivity to destination services (e.g., Wiki Manager, Slack ingest, etc.)

## Configuration

### 1. Environment Variables
```bash
cd /path/to/webhook-router

# Copy the example environment file
cp router/.env.example router/.env

# Edit with your values
nano router/.env
```

**Required Variables:**
- `ROUTER_INGRESS_KEY`: Shared secret for authentication (generate with `openssl rand -hex 32`)

**Optional Variables:**
- Authentication tokens for internal services (set only those referenced in `routes.yml`)

### 2. Routes Configuration
`router/routes.yml` is gitignored, so create it from the example and configure your destination services. It must exist before you build the image:
```bash
cp router/routes.yml.example router/routes.yml
nano router/routes.yml
```

Example configuration:
```yaml
destinations:
  my-service:
    method: POST
    url: http://internal-service:8080/webhook
    auth_env: MY_SERVICE_TOKEN  # optional
    timeout_seconds: 30
  my-service.stale:
    method: GET
    url: http://internal-service:8080/api/stale
    allowed_params: [days]  # optional, see below
```

#### Query parameters
A route's `allowed_params` lists the query parameters callers may set on it. Callers send them in an optional `params` object next to `payload`:
```json
{"destination": "my-service.stale", "params": {"days": 10}, "payload": {}}
```
The router requests `/api/stale?days=10`. Without `params`, it requests the route's `url` exactly as written.

- Routes without `allowed_params` accept no params.
- The router returns 400 if `params` is not an object, contains a name that isn't in the list, or has a value that isn't a string, number or boolean (`null` is rejected). Booleans are sent as `true` and `false`.
- Query values fixed in the `url` still apply, and `params` are added after them.
- Don't put a default for an allowed param in the `url`; let the destination service supply it. `?days=14` plus `"days": 10` would give `?days=14&days=10`, and many frameworks read the first value. The router refuses to start if it finds this.
- Params only fill the query string. Path segments are still fixed in the `url`.

### 3. Compose File
`docker-compose.yml` is gitignored too. In production, bind the router's port to the host's Tailscale IP (`100.x.x.x:8091:8080`):
```bash
cp docker-compose.example.yml docker-compose.yml
nano docker-compose.yml
```

## Deployment

### Build and Start Router Service
```bash
# Build and start only the router service
docker compose --profile router up --build -d

# Or for development with logs:
docker compose --profile router up --build
```

### Verify Deployment
```bash
# Check container status
docker compose --profile router ps

# View logs
docker compose --profile router logs -f router
```

The router service will be available on port 8091 (mapped from container port 8080).

## Testing

### Health Check
```bash
# Returns the service status and the number of destinations loaded
curl http://localhost:8091/health
```
If you bound the port to the Tailscale IP, use that instead of `localhost`, here and below.

### Full Webhook Test
```bash
# Send a payload to one of your destinations
curl -X POST http://localhost:8091/ingest \
  -H "Authorization: Bearer YOUR_ROUTER_INGRESS_KEY" \
  -H "Content-Type: application/json" \
  -d '{"destination": "my-service", "payload": {"test": "data"}}'
```

Replace `YOUR_ROUTER_INGRESS_KEY` with the value from your `.env` file, and `my-service` with a destination from your `routes.yml`. This sends a real request to that service.

## Monitoring

### Logs
```bash
# Follow router logs
docker compose --profile router logs -f router

# View recent logs
docker compose --profile router logs --tail=50 router
```

### Container Status
```bash
# Check running containers
docker compose --profile router ps

# Check resource usage
docker stats $(docker compose --profile router ps -q)
```

## Troubleshooting

### Common Issues

**Container fails to start:**
- Check `.env` file exists and `ROUTER_INGRESS_KEY` is set
- Verify `routes.yml` is valid YAML and contains required fields
- Check that no route sets one of its `allowed_params` in its `url`
- Check logs: `docker compose --profile router logs router`

**Authentication failures:**
- Ensure the `Authorization: Bearer <key>` header matches `ROUTER_INGRESS_KEY`
- Check logs for authentication errors

**Forwarding failures:**
- Verify destination URLs are reachable from the container
- Check authentication tokens are set for services requiring them
- Review timeout settings in `routes.yml`

**Network issues:**
- Ensure destination services are running and accessible
- Check firewall rules if running on different networks

### Debugging
```bash
# Enter container for debugging
docker compose --profile router exec router bash

# Check environment variables
docker compose --profile router exec router env | grep ROUTER

# Test internal connectivity (the image has no curl)
docker compose --profile router exec router python -c \
  "import requests; print(requests.get('http://destination-service:port/health', timeout=5))"
```

## Maintenance

### Updates
```bash
# Pull latest changes
git pull

# Rebuild and restart
docker compose --profile router up --build -d
```

### Backups
- Backup `router/.env` (contains secrets)
- Backup `router/routes.yml` (contains configuration)

### Cleanup
```bash
# Stop and remove containers
docker compose --profile router down

# Remove images (optional)
docker compose --profile router down --rmi all
```

## Security Notes
- Keep `ROUTER_INGRESS_KEY` secure and rotate periodically
- Use strong, unique tokens for internal service authentication
- Monitor logs for unauthorized access attempts
- Consider network segmentation for production deployments
