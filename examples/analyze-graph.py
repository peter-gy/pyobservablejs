# /// script
# dependencies = [
#     "marimo",
#     "pyobservablejs",
# ]
# requires-python = ">=3.11"
# ///

import marimo

__generated_with = "0.23.14"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    import observablejs as obs

    return mo, obs


@app.cell(hide_code=True)
def _(mo, obs):
    notebook = obs.Notebook(
        obs.js(
            """
            const cylinders = view(Inputs.select(
              ["All", ...new Set(cars.map((d) => d.cylinders))],
              {label: "Cylinders", value: "All"}
            ));
            """,
            key="cylinder_control",
        ),
        obs.js(
            """
            const filteredCars = cylinders === "All"
              ? cars
              : cars.filter((d) => d.cylinders === cylinders);
            """,
            key="filtered_cars",
            display=False,
        ),
        obs.js("Inputs.table(filteredCars)", key="table"),
    )

    mo.output.replace(notebook)
    return (notebook,)


@app.cell(hide_code=True)
def _(mo, notebook):
    mo.mermaid(notebook.graph.to_mermaid())


if __name__ == "__main__":
    app.run()
