# Third-party notices

## hermes-web-search-plus

- Source repository: <https://github.com/robbyczgw-cla/hermes-web-search-plus>
- Reference commit: [`cfedb18be313820be4e1f7f0e94470d8820b5b4b`](https://github.com/robbyczgw-cla/hermes-web-search-plus/commit/cfedb18be313820be4e1f7f0e94470d8820b5b4b)
- Copyright (c) 2026 Robby
- License: MIT. The original notice and full license text are included in [LICENSE](LICENSE).

The standalone provider adapters adapt the request and response logic from
`wsp_core/providers.py` and domain-operator handling from
`wsp_core/provider_dispatch.py`. The URL utilities adapt checks and redirect
handling from `wsp_core/urls.py`, `wsp_core/extract.py`, and
`wsp_core/result_redirects.py`. Configuration placeholder recognition and
error classification adapt logic from `wsp_core/env_loader.py`,
`wsp_core/errors_v3.py`, and `wsp_core/http_client.py`. The standalone command,
settings loader, bounded HTTP transport, direct text extractor, and cache have
independent implementations and local state.
