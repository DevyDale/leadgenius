# Vendored front-end libraries

Pinned copies served from this server instead of public CDNs
(production readiness audit SEC-12): a compromised or changed CDN file
can no longer run in the staff workspace, and the pages' Content-Security-
Policy (`project/urls.py`, `serve_page`) only allows scripts from this
origin plus Google and Apple sign-in.

| Library | Version | Source |
|---|---|---|
| Vue (global production build) | 3.5.47 | unpkg.com/vue@3.5.47/dist/vue.global.prod.js |
| axios | 1.22.0 | unpkg.com/axios@1.22.0/dist/axios.min.js |
| Tailwind CSS (in-browser build) | 3.4.17 | cdn.tailwindcss.com/3.4.17 |
| dotlottie-wc | 0.8.5 | unpkg.com/@lottiefiles/dotlottie-wc@0.8.5/dist/ (all chunks) |
| dotlottie-web renderer (WebAssembly) | 0.54.1 | cdn.jsdelivr.net/npm/@lottiefiles/dotlottie-web@0.54.1/dist/dotlottie-player.wasm |
| Font Awesome Free (CSS and webfonts) | 6.6.0 | cdnjs.cloudflare.com/ajax/libs/font-awesome/6.6.0/ |
| Lottie animations | - | lottie.host (the files the pages used), in `lottie/` |

Two local changes:
- `dotlottie-wc/chunk-O5GEFJ54.js` loads the renderer from
  `/static/vendor/dotlottie-wc/dotlottie-player.wasm` instead of jsDelivr
  (search for that path to find it).
- The `//# sourceMappingURL=...` comments are removed from the axios and
  dotlottie-wc files. The `.map` files are not vendored, and WhiteNoise's
  manifest storage fails `collectstatic` (so the image build) on a
  reference to a missing file.

To upgrade a library, download the new pinned file, replace it here, update
this table and the SHA-256 list below, and check the pages in a browser.

Tailwind still compiles styles in the browser. Building a static stylesheet
with the Tailwind CLI would make first paint faster; it is a known
improvement, not a security issue (KNOWN_LIMITATIONS.md).

## SHA-256
5c7dd272658aa531c4af2ff150861b12e0e72ee5beed1970aaf8219ad1369e3a  ./axios/axios.min.js
77d4e982c479a17066a4b03d186936eb5d1b17a96474d8119d2d0e5db7ad908c  ./dotlottie-wc/chunk-2KOBN6OY.js
8ef360fc42f37bd458a26cdcb9f0af63a486db80517f3452749560474aaa7a0f  ./dotlottie-wc/chunk-KZJ357XM.js
acaf0511b23dfe38f52d61f8b12bb6e53529d271661c6cf949778c989aada817  ./dotlottie-wc/chunk-O5GEFJ54.js
13bb86d219fe7f91e3ab58a5682be168b669cd4b283b9274a69011eae845a440  ./dotlottie-wc/dotlottie-player.wasm
cdcc69b8df2a9c780e5414a9332212ee7d59f8930409067cf27f4b93b58eb469  ./dotlottie-wc/dotlottie-wc.js
e5e202e3c899507992952533f57b634722b69b34241d271963559d31aa33ef81  ./fontawesome/css/all.min.css
bc844b5b02d3f3adabb514de4e0c0208252d3123413bd03f6287fa446acee859  ./fontawesome/webfonts/fa-brands-400.ttf
c411f11975d26eb04cd2aa3c071181d4b18e489f1fb97060d4176a3531dfb36e  ./fontawesome/webfonts/fa-brands-400.woff2
64f9fb623681f112261e9a2f97826782439f3925dea8f44a57d1e4db95ba6cfd  ./fontawesome/webfonts/fa-regular-400.ttf
c732f106e91bc618767fbac8e2c7b27e5c736d477b2bb4fb83f597a43198c33c  ./fontawesome/webfonts/fa-regular-400.woff2
31f099c13f6e4ba05f1b471bf170cb5493249474222917372de3ca5cf29e6a1a  ./fontawesome/webfonts/fa-solid-900.ttf
1f0189e087fcefbf654fad74a3a06668b782c01353a61d5c0b7f0bf23e33c020  ./fontawesome/webfonts/fa-solid-900.woff2
a6274a12fd3f5f1ea05fc9b4677959b31fd101fdac4f0d09c17159c414d36d23  ./fontawesome/webfonts/fa-v4compatibility.ttf
2aca24b35bd41474dcc5e7fb5f11ec43fa06e3ac1d0035ad41108fa6b30b0871  ./fontawesome/webfonts/fa-v4compatibility.woff2
4f0a2fbad3fa3308ce8227d96205c03ac6da70f765fa877ff33d6ebf476bf006  ./lottie/1e9943e4-d553-4a0d-81e1-a82f81e8a920-4cBKCJbOdT.lottie
f4e3b4167e0d9bfb2b42ed21e4a093538b611e5c3e1bdf2a0a20ab973c537f0c  ./lottie/3cee2be7-3dc8-4fa9-8e04-cbc37e6eca6d-En6hmceYyc.lottie
8340c8f500c78a7ebe7f7f58d234c96686db313daaf2d73fbe96f6e5b9c9139f  ./lottie/e9708fb4-6571-4c87-bdc0-6a77971defe5-cXKtlzOZSU.lottie
5c2d44571d971755ce45663d1ab84565344e7f37ed6486ea9cb3c67506fd6758  ./lottie/ef648f0f-6118-475c-9753-6ff4ba099114-P33iyR6Mqn.lottie
176e894661aa9cdc9a5cba6c720044cbbf7b8bd80d1c9a142a7c24b1b6c50d15  ./tailwindcss/tailwindcss-play-3.4.17.js
1b419f3d6630a59dedf1151e1f391cdb368fbf54eb1e0d6fac6a7261e948e96f  ./vue/vue.global.prod.js
