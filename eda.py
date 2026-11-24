# /// script
# dependencies = [
#     "marimo>=0.25.2",
# ]
# ///
import marimo

__generated_with = "0.25.2"
app = marimo.App(width="medium")


@app.cell
def _():
    import marimo as mo
    import pandas as pd
    from matplotlib import pyplot as plt

    return pd, plt


@app.cell(hide_code=True)
def _(pd):
    data = pd.read_csv("solar_data.csv")
    return (data,)


@app.cell
def _(data, plt):
    plt.plot(data.importPower_W)
    return


if __name__ == "__main__":
    app.run()
