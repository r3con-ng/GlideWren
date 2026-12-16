.PHONY: build check gui doctor media
build:
	cargo build --release --locked
check: build
	cargo fmt --check
	cargo clippy --locked --all-targets -- -D warnings
	cargo test --locked
	/usr/bin/python3 -m unittest discover -v -s tests
gui: build
	./glidewren.sh gui
doctor:
	./glidewren.sh doctor
media:
	./scripts/setup-media
