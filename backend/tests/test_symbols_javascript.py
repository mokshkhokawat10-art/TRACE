"""JavaScript and TypeScript structural analysis (tree-sitter)."""

from __future__ import annotations

from app.analyzers.symbols import StructureAnalyzer
from app.analyzers.symbols.base import StructureResult, UsageKind
from app.models.enums import ParameterKind, StructureStatus, SymbolModifier, SymbolType, Visibility
from app.models.symbols import Symbol

JS = """\
import React, { useState as useLocalState } from 'react';
import * as utils from './utils';
const fs = require('fs');
const { helper, other: renamed } = require('./helpers');

export function greet(name) {
  function inner() { return name; }
  return inner();
}

export const add = (a, b = 2) => a + b;
const multiply = function (a, ...rest) { return a; };
let counter = 0;
const MAX_SIZE = 10;

export default class Store extends Base {
  #secret = 1;
  static create() { return new Store(); }
  async load(id) { return id; }
  get size() { return 1; }
  *items() { yield 1; }
  handle = (event) => { this.load(event); };
}

describe('suite', () => {
  const local = 1;
  function helperInCallback() {}
});

export { multiply as times };
"""

TS = """\
import { Injectable } from '@angular/core';
import type { Repo } from './repo';

export interface Shape extends Base, Named<string> {
  area(): number;
  name?: string;
}

export type Id = string | number;

export enum Color { Red, Green = 2 }

@Injectable()
export class Circle extends BaseShape implements Shape {
  private readonly radius: number = 1;
  static count = 0;
  constructor(radius: number) { super(); }
  async area(scale?: number, ...rest: number[]): Promise<number> { return 1; }
  protected describe(): string { return 'circle'; }
}

export abstract class Abstract {
  abstract run(): void;
}

namespace Geometry {
  export function distance(a: number, b: number): number { return a - b; }
}

export function overloaded(a: string): void;
export function overloaded(a: any) {}
"""


def analyze(language: str, text: str, path: str) -> StructureResult:
    return StructureAnalyzer().analyze(language, text, path)


def by_name(result: StructureResult) -> dict[str, Symbol]:
    return {symbol.qualified_name: symbol for symbol in result.symbols}


def types_of(result: StructureResult) -> dict[str, SymbolType]:
    return {symbol.qualified_name: symbol.symbol_type for symbol in result.symbols}


# --- JavaScript ---------------------------------------------------------------------------


def test_javascript_functions_arrows_classes_and_methods() -> None:
    result = analyze("JavaScript", JS, "src/store.js")

    assert result.status is StructureStatus.PARSED
    assert types_of(result) == {
        "fs": SymbolType.VARIABLE,
        "greet": SymbolType.FUNCTION,
        "greet.inner": SymbolType.FUNCTION,
        "add": SymbolType.FUNCTION,
        "multiply": SymbolType.FUNCTION,
        "counter": SymbolType.VARIABLE,
        "MAX_SIZE": SymbolType.CONSTANT,
        "Store": SymbolType.CLASS,
        "Store.#secret": SymbolType.PROPERTY,
        "Store.create": SymbolType.METHOD,
        "Store.load": SymbolType.ASYNC_METHOD,
        "Store.size": SymbolType.METHOD,
        "Store.items": SymbolType.METHOD,
        "Store.handle": SymbolType.METHOD,
        "helperInCallback": SymbolType.FUNCTION,
    }


def test_javascript_callback_locals_are_not_module_symbols() -> None:
    names = by_name(analyze("JavaScript", JS, "src/store.js"))
    assert "local" not in names  # declared inside an anonymous callback


def test_javascript_methods_modifiers_and_visibility() -> None:
    symbols = by_name(analyze("JavaScript", JS, "src/store.js"))

    assert SymbolModifier.STATIC in symbols["Store.create"].metadata.modifiers
    assert SymbolModifier.ACCESSOR in symbols["Store.size"].metadata.modifiers
    assert SymbolModifier.GENERATOR in symbols["Store.items"].metadata.modifiers
    assert symbols["Store.#secret"].metadata.visibility is Visibility.PRIVATE
    assert symbols["Store.load"].metadata.visibility is Visibility.PUBLIC
    assert symbols["Store"].metadata.bases == ["Base"]


def test_javascript_exports() -> None:
    symbols = by_name(analyze("JavaScript", JS, "src/store.js"))

    assert SymbolModifier.EXPORTED in symbols["greet"].metadata.modifiers
    assert SymbolModifier.EXPORTED in symbols["add"].metadata.modifiers
    assert SymbolModifier.DEFAULT_EXPORT in symbols["Store"].metadata.modifiers
    assert SymbolModifier.EXPORTED in symbols["multiply"].metadata.modifiers  # export { multiply as times }
    assert SymbolModifier.EXPORTED not in symbols["counter"].metadata.modifiers


def test_javascript_imports_and_requires_become_bindings() -> None:
    bindings = {b.name: (b.module, b.imported_name) for b in analyze("JavaScript", JS, "src/store.js").bindings}

    assert bindings == {
        "React": ("react", "default"),
        "useLocalState": ("react", "useState"),
        "utils": ("./utils", None),
        "fs": ("fs", None),
        "helper": ("./helpers", "helper"),
        "renamed": ("./helpers", "other"),
    }


def test_javascript_parameters_and_locations() -> None:
    symbols = by_name(analyze("JavaScript", JS, "src/store.js"))

    add = symbols["add"]
    assert [(p.name, p.default) for p in add.metadata.parameters] == [("a", None), ("b", "2")]
    assert (add.start_line, add.start_column) == (11, 13)  # spans ``add = (a, b = 2) => a + b``
    multiply = symbols["multiply"]
    assert [(p.name, p.kind) for p in multiply.metadata.parameters] == [
        ("a", ParameterKind.POSITIONAL), ("rest", ParameterKind.VAR_POSITIONAL),
    ]
    greet = symbols["greet"]
    assert (greet.start_line, greet.end_line) == (6, 9)
    assert symbols["greet.inner"].parent_id == greet.id


def test_jsx_file_parses() -> None:
    text = "export function App() {\n  return <div className='x'>{items.map(i => <Item key={i} />)}</div>;\n}\n"
    result = analyze("JavaScript", text, "src/App.jsx")

    assert result.status is StructureStatus.PARSED
    assert types_of(result) == {"App": SymbolType.FUNCTION}


# --- TypeScript ---------------------------------------------------------------------------


def test_typescript_symbol_types() -> None:
    result = analyze("TypeScript", TS, "src/shapes.ts")

    assert result.status is StructureStatus.PARSED
    assert types_of(result) == {
        "Shape": SymbolType.INTERFACE,
        "Shape.area": SymbolType.METHOD,
        "Shape.name": SymbolType.PROPERTY,
        "Id": SymbolType.TYPE,
        "Color": SymbolType.ENUM,
        "Color.Red": SymbolType.CONSTANT,
        "Color.Green": SymbolType.CONSTANT,
        "Circle": SymbolType.CLASS,
        "Circle.radius": SymbolType.PROPERTY,
        "Circle.count": SymbolType.PROPERTY,
        "Circle.constructor": SymbolType.METHOD,
        "Circle.area": SymbolType.ASYNC_METHOD,
        "Circle.describe": SymbolType.METHOD,
        "Abstract": SymbolType.CLASS,
        "Abstract.run": SymbolType.METHOD,
        "Geometry": SymbolType.MODULE,
        "Geometry.distance": SymbolType.FUNCTION,
        "overloaded": SymbolType.FUNCTION,
    }


def test_typescript_classes_heritage_and_decorators() -> None:
    result = analyze("TypeScript", TS, "src/shapes.ts")
    symbols = by_name(result)
    circle = symbols["Circle"]

    assert circle.decorators == ["@Injectable()"]
    assert circle.metadata.bases == ["BaseShape", "Shape"]
    uses = {(use.usage, use.parts) for use in result.uses if use.source_id == circle.id}
    assert uses == {(UsageKind.EXTENDS, ("BaseShape",)), (UsageKind.IMPLEMENTS, ("Shape",))}
    shape_uses = {use.parts for use in result.uses if use.source_id == symbols["Shape"].id}
    assert shape_uses == {("Base",), ("Named",)}


def test_typescript_members_visibility_and_modifiers() -> None:
    symbols = by_name(analyze("TypeScript", TS, "src/shapes.ts"))

    radius = symbols["Circle.radius"]
    assert radius.metadata.visibility is Visibility.PRIVATE
    assert SymbolModifier.READONLY in radius.metadata.modifiers
    assert SymbolModifier.STATIC in symbols["Circle.count"].metadata.modifiers
    assert symbols["Circle.describe"].metadata.visibility is Visibility.PROTECTED
    run = symbols["Abstract.run"]
    assert {SymbolModifier.ABSTRACT, SymbolModifier.DECLARATION} <= set(run.metadata.modifiers)
    assert SymbolModifier.ABSTRACT in symbols["Abstract"].metadata.modifiers


def test_typescript_parameters_and_return_types() -> None:
    area = by_name(analyze("TypeScript", TS, "src/shapes.ts"))["Circle.area"]

    assert [(p.name, p.kind, p.annotation) for p in area.metadata.parameters] == [
        ("scale", ParameterKind.POSITIONAL, "number"),
        ("rest", ParameterKind.VAR_POSITIONAL, "number[]"),
    ]
    assert area.metadata.return_type == "Promise<number>"
    assert area.metrics is not None and area.metrics.parameter_count == 2


def test_typescript_overloads_and_exports() -> None:
    result = analyze("TypeScript", TS, "src/shapes.ts")
    signature, implementation = [symbol for symbol in result.symbols if symbol.name == "overloaded"]

    assert SymbolModifier.DECLARATION in signature.metadata.modifiers
    assert SymbolModifier.DECLARATION not in implementation.metadata.modifiers
    assert signature.id != implementation.id
    for name in ("Shape", "Id", "Color", "Circle", "Abstract"):
        assert SymbolModifier.EXPORTED in by_name(result)[name].metadata.modifiers


def test_typescript_imports() -> None:
    bindings = {b.name: (b.module, b.imported_name) for b in analyze("TypeScript", TS, "src/shapes.ts").bindings}
    assert bindings == {"Injectable": ("@angular/core", "Injectable"), "Repo": ("./repo", "Repo")}


def test_tsx_uses_the_tsx_grammar() -> None:
    text = "export const Button = (props: Props) => <button onClick={props.onClick}>{props.label}</button>;\n"
    assert analyze("TypeScript", text, "src/Button.ts").status is StructureStatus.PARTIAL  # JSX is not valid .ts
    result = analyze("TypeScript", text, "src/Button.tsx")
    assert result.status is StructureStatus.PARSED
    assert types_of(result) == {"Button": SymbolType.FUNCTION}


def test_typescript_metrics() -> None:
    text = (
        "function route(a: number, b?: string): number {\n"
        "  if (a > 1 && b) {\n"
        "    for (const x of [1, 2]) { if (x) { return x; } }\n"
        "  } else if (b ?? a) {\n"
        "    return a ? 1 : 2;\n"
        "  }\n"
        "  switch (a) { case 1: return 1; default: return 0; }\n"
        "}\n"
    )
    metrics = by_name(analyze("TypeScript", text, "a.ts"))["route"].metrics

    assert metrics is not None
    # 1 + if + && + for + if + else-if + ?? + ternary + case (default excluded)
    assert metrics.cyclomatic_complexity == 9
    assert metrics.nesting_depth == 3
    assert metrics.line_count == 8


def test_syntax_errors_give_partial_results() -> None:
    text = "export function ok() { return 1; }\nfunction broken( {\n  return 2;\n"
    result = analyze("TypeScript", text, "src/broken.ts")

    assert result.status is StructureStatus.PARTIAL
    assert "ok" in by_name(result)


def test_empty_typescript_file() -> None:
    result = analyze("TypeScript", "", "src/empty.ts")
    assert (result.status, result.symbols) == (StructureStatus.PARSED, ())


def test_large_typescript_file_does_not_crash_the_process(tmp_path) -> None:
    """tree-sitter 0.26.0 corrupted memory on files like this (the process died with an access violation,
    taking the whole API down). Run in a subprocess so a crash fails this test instead of pytest."""
    import subprocess
    import sys
    from pathlib import Path

    interfaces = "".join(
        f"export interface Item{index} {{\n" + "".join(f"  field{field}: string | null;\n" for field in range(8)) + "}\n\n"
        for index in range(40)
    )
    source = tmp_path / "types.ts"
    source.write_text(interfaces + "export function total(items: Item0[]): number {\n  return items.length;\n}\n",
                      encoding="utf-8")
    script = (
        "import sys\n"
        "from app.analyzers.symbols import StructureAnalyzer\n"
        "text = open(sys.argv[1], encoding='utf-8').read()\n"
        "result = StructureAnalyzer().analyze('TypeScript', text, 'types.ts')\n"
        "print(result.status.value, len(result.symbols))\n"
    )
    backend = Path(__file__).resolve().parents[1]
    completed = subprocess.run([sys.executable, "-c", script, str(source)], cwd=backend, capture_output=True, text=True,
                               timeout=120)
    assert completed.returncode == 0, completed.stderr[-2000:]
    status, count = completed.stdout.split()
    assert status == "parsed" and int(count) == 40 * 9 + 1
