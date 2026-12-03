"""Render the measured experiment tables for the IEEE paper."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import mean


def correct(rows):
    return sum(row["expected"] == row["actual"] for row in rows)


def fields(rows):
    scored = [row for row in rows if row.get("fields_ok") is not None]
    return f"{sum(row['fields_ok'] for row in scored)}/{len(scored)}" if scored else "--"


def table(caption, columns, headers, rows):
    return "\n".join([
        r"\begin{table}[!t]", r"\centering", rf"\caption{{{caption}}}",
        rf"\begin{{tabular}}{{{columns}}}", r"\toprule", " & ".join(headers) + r" \\",
        r"\midrule", *(" & ".join(row) + r" \\" for row in rows),
        r"\bottomrule", r"\end{tabular}", r"\end{table}", "",
    ])


def main():
    folder = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--urban", action="store_true")
    args = parser.parse_args()
    suffix = "_urbano" if args.urban else ""
    data = json.loads((folder.parent / "eval" / f"experiments{suffix}.json").read_text(encoding="utf-8"))
    if [len(data[key]) for key in ("E1", "E2", "E3")] != [3, 3, 2]:
        raise SystemExit("E1, E2 and E3 must be complete before building the final tables.")
    e1 = []
    for name, profile in data["E1"].items():
        rows = profile["runs"]
        guesses = defaultdict(list)
        for row in rows:
            guesses[row["id"]].append(row["actual"])
        stable = sum(None not in values and len(set(values)) == 1 for values in guesses.values())
        settings = "/".join(str(value) for value in profile["sampling"])
        e1.append((name[:3].title(), settings, f"{correct(rows)}/{len(rows)}", fields(rows),
                   f"{stable}/{len(guesses)}", f"{mean(row['seconds'] for row in rows):.2f}"))
    e2 = [(name, f"{correct(rows)}/{len(rows)}", fields(rows), f"{mean(row['seconds'] for row in rows):.2f}",
           str(sum(row["error"] is not None for row in rows))) for name, rows in data["E2"].items()]
    e3 = [("Con memoria" if name == "memory" else "Sin memoria",
           f"{sum(row['success'] for row in rows)}/{len(rows)}", str(sum(row['llm_calls'] for row in rows)),
           f"{mean(row['seconds'] for row in rows):.2f}", str(sum(row['fallbacks'] for row in rows)))
          for name, rows in data["E3"].items()]
    n_conv = len(next(iter(data["E3"].values())))
    text = table(f"E1: muestreo del nodo extract, {data.get('cases', 22)} casos y tres repeticiones", "llrrrr",
                 ["Perfil", "T/p/k", "Intención", "Campos", "Estables", "s/llam."], e1)
    text += table("E2: estrategia de prompting (perfil determinista)", "lrrrr",
                  ["Estrategia", "Intención", "Campos", "s/llam.", "Errores"], e2)
    text += table(f"E3: memoria en {n_conv} conversaciones de varios turnos", "lrrrr",
                  ["Diseño", "Éxito", "Llam.", "s/conv.", "Respaldos"], e3)
    if args.urban:
        no_memory, memory = e3
        text += (
            "En E1, cada perfil procesa la primera solicitud de cada escenario tres veces con la misma cadena "
            r"del nodo \texttt{extract}. Campos cuenta los casos de un turno con origen, destino, batería y reserva "
            "correctos; Estables, los casos con la misma intención en las tres repeticiones. En E2, las tres "
            "variantes comparten esquema, parser y regla de puntuación.\n\n"
            f"En E3, la memoria permitió resolver {memory[1]} conversaciones frente a {no_memory[1]} "
            f"sin conservar el contexto. Las llamadas fueron {memory[2]} con memoria y {no_memory[2]} sin ella. "
            f"Los tiempos medios observados fueron {memory[3]} s y {no_memory[3]} s por conversación, respectivamente.\n"
        )
    (folder / f"results{suffix}.tex").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
