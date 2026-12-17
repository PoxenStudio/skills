.PHONY: all build clean list

SKILL ?= all

all: build

build:
	./build.sh $(SKILL)

build-%:
	./build.sh $*

clean:
	rm -rf dist

list:
	@for dir in */; do [ -f "$$dir/SKILL.md" ] && basename "$$dir"; done
