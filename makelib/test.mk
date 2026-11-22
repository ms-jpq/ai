.PHONY: test test.node

test: test.node

test.node: ./node_modules/.bin
	npm run test
