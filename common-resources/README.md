# Common Message Resources

This directory is the shared source catalog for messages consumed by
micro-frontends and services. API responses carry a stable `message_key` and
interpolation `params`; the client selects a locale catalog and falls back to
the English `message` included in the response when a key is unavailable.

## Layout

```text
common-resources/
  locales/
    en/
      shared.json
      geo-backend.json
    hi/
      shared.json
      geo-backend.json
```

Each locale contains the same namespaces. `shared` holds cross-service
vocabulary and generic validation messages; each service gets its own file and
namespace (`geoBackend` for this API). Future services and micro-frontends
should add their own namespace files instead of adding keys to another
service's namespace.

For example, a billing service can add `locales/en/billing-service.json` and
`locales/hi/billing-service.json` with a `billingService` root namespace; an
admin micro-frontend can use an `adminWeb` namespace. Keep namespace IDs stable
even if a product's display name changes.

## Key conventions

- Use the full namespace and domain in API keys, for example
  `geoBackend.errors.places.notFound`.
- Keep names and domains stable; organize them by feature and use
  `lowerCamelCase` for key segments.
- Keep machine-readable API error `code` values separate from display keys.
- Use `{parameter}` placeholders in every locale for dynamic values. The API
  returns matching values in the response's `params` object.
- When adding a key, add it to every supported locale and update the API
  message-key mapping and tests.

Clients can merge the namespace JSON objects for a locale and resolve the
dot-separated `message_key`; the backend does not choose the user's locale.
