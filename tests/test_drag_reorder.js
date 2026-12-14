#!/usr/bin/env node
// Regression tests for the LoRA card drag-reorder insertion logic.
//
// Extracts getInsertionIndex() from the shipped frontend source
// (../js/magik_extended_lora_loader.js) and runs it against synthetic card
// layouts for 1-4 columns, asserting the computed insertion index.
//
// Run from the pack directory:  node tests/test_drag_reorder.js
// Exit code 0 = all checks passed.

const fs = require("fs");
const path = require("path");

const SRC = fs.readFileSync(
    path.join(__dirname, "..", "js", "magik_extended_lora_loader.js"),
    "utf8"
);

// Extract a top-level function by name using brace matching. The functions
// under test contain no braces inside strings or comments, so a simple
// depth counter is safe.
function extractFunction(name) {
    const sig = SRC.indexOf(`function ${name}(`);
    if (sig < 0) throw new Error(`function ${name} not found in source`);
    const open = SRC.indexOf("{", sig);
    let depth = 0;
    for (let i = open; i < SRC.length; i++) {
        if (SRC[i] === "{") depth++;
        else if (SRC[i] === "}") {
            depth--;
            if (depth === 0) return SRC.slice(sig, i + 1);
        }
    }
    throw new Error(`unbalanced braces in ${name}`);
}

const FN_SOURCE = extractFunction("getInsertionIndex");

const CARD_W = 100;
const CARD_H = 60;
const GAP = 6;

// Synthetic card rects matching applyColumns(): flex column for 1 column,
// `repeat(cols, minmax(0, 1fr))` grid otherwise. Cards flow in reading order.
function cardRects(count, cols) {
    const rects = [];
    for (let i = 0; i < count; i++) {
        const row = Math.floor(i / cols);
        const col = i % cols;
        const left = col * (CARD_W + GAP);
        const top = row * (CARD_H + GAP);
        rects.push({
            left,
            top,
            right: left + CARD_W,
            bottom: top + CARD_H,
            width: CARD_W,
            height: CARD_H,
        });
    }
    return rects;
}

// Build getInsertionIndex closed over fake DOM state: direct eval binds the
// function's free variables (currentRows, list) to the locals below.
function insertionFn(display, rects) {
    const rows = rects.map((r) => ({ getBoundingClientRect: () => r }));
    const list = { style: { display } };
    const currentRows = () => rows;
    return eval(`(${FN_SOURCE})`);
}

let passed = 0;
let failed = 0;

function check(name, actual, expected) {
    if (actual === expected) {
        passed++;
        console.log(`[PASS] ${name}`);
    } else {
        failed++;
        console.log(`[FAIL] ${name}: got ${actual}, expected ${expected}`);
    }
}

// ---------------------------------------------------------------------------
// Grid mode (columns > 1): the vertical-override fix.
//
// Before the fix, the before/after decision used the X axis only, so a
// pointer in the vertical gap between grid rows could resolve to the wrong
// side of the nearest card (e.g. "before the first card" while hovering
// below it). Above/below the nearest card must now decide the side; the
// X-half rule still applies while the pointer is inside the card.
// ---------------------------------------------------------------------------
{
    // 2 columns: [A][B] / [C][D]
    const fn = insertionFn("grid", cardRects(4, 2));

    check(
        "grid(2): below first card, left half -> after it (not before/top)",
        fn(10, 62),
        1
    );
    check("grid(2): above first card -> before it (start)", fn(50, -10), 0);
    check(
        "grid(2): inside card left half -> before it (X rule kept)",
        fn(10, 30),
        0
    );
    check(
        "grid(2): inside card right half -> after it (X rule kept)",
        fn(90, 30),
        1
    );
    check(
        "grid(2): below top-right card, left half -> after it (before C)",
        fn(110, 63),
        2
    );
    check(
        "grid(2): just above bottom-left card -> before it (not after)",
        fn(90, 65),
        2
    );
}

{
    // 3 columns: one full row [A][B][C]
    const fn = insertionFn("grid", cardRects(3, 3));

    check("grid(3): below last card -> end of list", fn(222, 80), 3);
    check(
        "grid(3): right of last card (inside its band) -> end of list",
        fn(322, 30),
        3
    );
    check("grid(3): left of first card -> start of list", fn(-10, 30), 0);
}

{
    // 4 columns: two full rows
    const fn = insertionFn("grid", cardRects(8, 4));

    check(
        "grid(4): row gap nearer the upper card -> after the upper card",
        fn(116, 62),
        2
    );
    check(
        "grid(4): row gap nearer the lower card -> before the lower card",
        fn(116, 64),
        5
    );
}

// ---------------------------------------------------------------------------
// Flex mode (1 column): behavior must be unchanged (Y-half rule).
// ---------------------------------------------------------------------------
{
    const fn = insertionFn("flex", cardRects(4, 1));

    check("flex(1): inside top half of card 0 -> before it", fn(50, 10), 0);
    check("flex(1): inside bottom half of card 0 -> after it", fn(50, 50), 1);
    check("flex(1): above first card -> start", fn(50, -10), 0);
    check("flex(1): below last card -> end", fn(50, 278), 4);
}

// ---------------------------------------------------------------------------
// Degenerate cases
// ---------------------------------------------------------------------------
{
    check("grid: no rows -> 0", insertionFn("grid", [])(50, 50), 0);
    // A list that still contains the card (not a mid-drag state): the pointer
    // decides the side of the only card.
    check(
        "grid: single card, pointer below-right -> after it",
        insertionFn("grid", cardRects(1, 2))(200, 200),
        1
    );
    check(
        "grid: single card, pointer above-left -> before it",
        insertionFn("grid", cardRects(1, 2))(-50, -50),
        0
    );
}

console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed === 0 ? 0 : 1);