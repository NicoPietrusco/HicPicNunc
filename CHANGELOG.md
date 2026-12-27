# Changelog

## [0.6.0](https://github.com/NicoPietrusco/HicPicNunc/compare/v0.5.0...v0.6.0) (2026-12-27)


### Features

* close the settings popover on outside click and save each change ([#122](https://github.com/NicoPietrusco/HicPicNunc/issues/122)) ([e8e6956](https://github.com/NicoPietrusco/HicPicNunc/commit/e8e6956c6bb0e7486c83a97deaeb4d8f37e9cb2f)), refs [#13](https://github.com/NicoPietrusco/HicPicNunc/issues/13)
* optionally sort exports into year and month folders ([#143](https://github.com/NicoPietrusco/HicPicNunc/issues/143)) ([a30f09f](https://github.com/NicoPietrusco/HicPicNunc/commit/a30f09f7c84cd740e9bb087ec3a5c3402a52627d))
* write google's date into photos that have none ([#144](https://github.com/NicoPietrusco/HicPicNunc/issues/144)) ([8091558](https://github.com/NicoPietrusco/HicPicNunc/commit/8091558f0fa394f723b2dc6f884fd053897827ce))

## [0.5.0](https://github.com/NicoPietrusco/HicPicNunc/compare/v0.4.3...v0.5.0) (2026-11-14)


### ⚠ BREAKING CHANGES

* drop the Intel macOS build ([#117](https://github.com/NicoPietrusco/HicPicNunc/issues/117))

### Features

* drop the Intel macOS build ([#117](https://github.com/NicoPietrusco/HicPicNunc/issues/117)) ([5bc9049](https://github.com/NicoPietrusco/HicPicNunc/commit/5bc9049d824ba0f6db957519120616794283600d))
* rename the data folder to HicPicNunc ([#115](https://github.com/NicoPietrusco/HicPicNunc/issues/115)) ([1b31a07](https://github.com/NicoPietrusco/HicPicNunc/commit/1b31a078c17efbafbfe9304e1aba51f295010a24))

## [0.4.3](https://github.com/NicoPietrusco/HicPicNunc/compare/v0.4.2...v0.4.3) (2026-11-13)


### Bug Fixes

* render picker metadata as text ([#33](https://github.com/NicoPietrusco/HicPicNunc/issues/33)) ([3ffccb1](https://github.com/NicoPietrusco/HicPicNunc/commit/3ffccb1d449990245a18292c10121640c87c7123))
* support HEIC photos and keep capture dates for PNG/HEIC ([#5](https://github.com/NicoPietrusco/HicPicNunc/issues/5)) ([a3982fc](https://github.com/NicoPietrusco/HicPicNunc/commit/a3982fcea0a1780038a30f84e3dc03fa274a6ac2))

## [0.4.2](https://github.com/NicoPietrusco/HicPicNunc/compare/v0.4.1...v0.4.2) (2026-11-03)


### Bug Fixes

* add an Applications link to the macOS disk image ([#103](https://github.com/NicoPietrusco/HicPicNunc/issues/103)) ([2415f0a](https://github.com/NicoPietrusco/HicPicNunc/commit/2415f0a97cbbce7dc7aefb9ea5d4a1d65ed81dc5))
* keep counting requests when a connection is reset ([#106](https://github.com/NicoPietrusco/HicPicNunc/issues/106)) ([704f0e6](https://github.com/NicoPietrusco/HicPicNunc/commit/704f0e6660873deccc34ad8015ca737fc9879ce5))
* quit the desktop app when its last tab closes ([#105](https://github.com/NicoPietrusco/HicPicNunc/issues/105)) ([340e777](https://github.com/NicoPietrusco/HicPicNunc/commit/340e7773467cefd4f005913b00bdd2f0d03debec))

## [0.4.1](https://github.com/NicoPietrusco/HicPicNunc/compare/v0.4.0...v0.4.1) (2026-10-24)


### Bug Fixes

* get new Picker download links when they expire ([#95](https://github.com/NicoPietrusco/HicPicNunc/issues/95)) ([d8e9657](https://github.com/NicoPietrusco/HicPicNunc/commit/d8e9657526b57d5a76c1311c639d1bb5d4269dd5))
* restore dates on large folders by uploading in chunks ([#93](https://github.com/NicoPietrusco/HicPicNunc/issues/93)) ([72ddd58](https://github.com/NicoPietrusco/HicPicNunc/commit/72ddd58371baaab13ed2719ce54ebd72a5710ae9))

## [0.4.0](https://github.com/NicoPietrusco/HicPicNunc/compare/v0.3.0...v0.4.0) (2026-10-18)


### Features

* **i18n:** translate the interface into Italian ([#73](https://github.com/NicoPietrusco/HicPicNunc/issues/73)) ([0de4481](https://github.com/NicoPietrusco/HicPicNunc/commit/0de4481c6550778dd63242890dbc33ebf02e59a0))
* **oauth:** add openid and email scopes with account chooser and revocation ([2a7e11b](https://github.com/NicoPietrusco/HicPicNunc/commit/2a7e11b162fe7d2e6302d78b7af40e821cea5408))
* **web:** add sign-out endpoint, identity display, and UI controls ([649545a](https://github.com/NicoPietrusco/HicPicNunc/commit/649545a20263da3579188d9f981f01f13fb60215))


### Bug Fixes

* address PR review comments for sign-out and account switcher ([fd27d6c](https://github.com/NicoPietrusco/HicPicNunc/commit/fd27d6c8635c845c895056ccc9655c7c6b6f5945))
* date exported files in the photo's own time zone ([10bf698](https://github.com/NicoPietrusco/HicPicNunc/commit/10bf698b32d1613137a6676511413366c52d81b8))
* handle granular consent and enforce Google Photos scope grant ([8d15b6d](https://github.com/NicoPietrusco/HicPicNunc/commit/8d15b6d6a69014a54dc8b0fa5337209c0cec52d8))
* keep cryptography 48 on Intel macOS so the app starts ([2a063be](https://github.com/NicoPietrusco/HicPicNunc/commit/2a063bec9748596428797b2263f3b390c7b96036))
* keep the color profile of re-encoded WebP copies ([be2e691](https://github.com/NicoPietrusco/HicPicNunc/commit/be2e691f735b69ae5be72f01f7e28a2f52bdbbd9))
* keep the original file names in exports ([#80](https://github.com/NicoPietrusco/HicPicNunc/issues/80)) ([c66f26f](https://github.com/NicoPietrusco/HicPicNunc/commit/c66f26f839e9c21ae0cb824209d6cd857f724e42))
