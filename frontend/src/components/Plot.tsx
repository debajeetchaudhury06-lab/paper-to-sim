// react-plotly.js's default export pulls in the full, unminified plotly.js.
// The factory lets us hand it the prebuilt minified bundle instead.
import createPlotlyComponent from 'react-plotly.js/factory'
import Plotly from 'plotly.js-dist-min'

const Plot = createPlotlyComponent(Plotly)
export default Plot
