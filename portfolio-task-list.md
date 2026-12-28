user feedback
1. Docking rows, igual que docking columns
2. Visibilidad destacada de las categorías que separan los tickers: domesticos, international, ETF
3. Prescindir de dichas categorías para ordenar los tickers en una lista única.
4. Cuando se compra en diferentes fechas cantidades de un mismo ticker, con quotation diferente, comprobar que el cálculo de plusvalia es correcto. Mostar el cálculo segregado y junto
5. *Para los ETF dar el mismo tratamiento que para las acciones: Momentum, bullish, LR50d slope, etc.
6. *Para los tickers Unclassified (Domestic, etc) ver explicación.
7. Performance Index: especificar si explica el desarrollo de la plusvalia o del total de la cartera. Hacer los dos en el mismo gráfico.
8. En Baskets el diseño de medidas es más extenso que en Holdings, incluye más medidas como R1M, Momentum, etc hacerlo común con todas las medidas.
9. En Baskets Extraer y ordenar sucesivas extracciones. Ej. Ordenar por momentum y un filtro de momentum trabajarlo ordenando RSI…
10.** Baskets, añadir como Benchmark las carteras con su título, integrando los valores presentes y los pasados ya vendidos, diferenciandolos…
11. En baskets poner los indicadores en rojo o verde para toda la lista incluidos los indices.
12.** * En los tickers identificar el Indice al que pertenecen
13. Performance,compare with: Indices y Baskets: separar visualmente los grupos
14, BCR Basket Chronological Reappraisal, evolución en el tiempo de un índice sintético por cada basket, ordenados por ranking presente, o por promedios móviles del ranking.
15. Establecimiento del drift por basket y por tickers, similar al del Trading, para ver si se acerca al target (30% up o así) y la velocidad de acercamiento.
16. Añadir "Mercado" e "Interés" a los Basket, Benchmark. Def "Personal" y "Curated" Cfr ToDo file
17. Three steps attrition process: Asistrader, Results €, Trading View positioning
18. Indicador Health en KPI de Portfolio y basket
19, Meter Unrealized por ticket: valoración por parámetros por health, añadiendo unrealized

tasks:
    T1 (1,2,3) Improvements on Holdings table:
    - a new option for making the table header remain sticky on top when scrolling down the table
    - there are special rows separating the different stock groups we want two things for those:
        - the user wants to toggle them, with an option simlar to the current dock columns
        - when they are toggled on, then he needs them to be more visible, in the sense of that we want a clearer visual hierrchy
    T2 (4,5) Check portfolio calculation process:
    - when we buy more than once the same stock, on different dates, how are we calculating the new value:
        - we need to take into account that one part of the total has been in the market longer than the other
        - what model are we using for these computations?
    T3 (7) We created a performance index for the portfolios and baskets:
    - it seems we are using the portfolio/basket value for the index
    - we would want to actually use the surplus/deficit for the index instead to avoid the distortion provided by the inflows and outflows
    - we would want to be able to toggle between the index based on the value, and the one based on the surplus, with the surplus version being the default 
    T4: Tasks related with holdings and baskets tables (we might need to have the same component for both):
        (8) The user is asking for the same KPIs visible for baskets, to be visible for holdings
        (9)  Baskets and Holdings Table: The user is asking for a multi sort by columns option (being able to sort per multiple columns and control the sorting hierarchy)
        (11) The benchmarks rows currently have the KPIs of each row in grey, the user asks for them to present the same coloring as the other elements
    T5: Performance Graph chips for comparison:
        - improve visual hierarchy so groups are better separated
        - dynamic coloring so we use contrasting colors, even if this means the color depends on the order we select them (keep this as a toggleable option, so the users can experiment the difference)

*1. Docking rows, igual que docking columns
*2. Visibilidad destacada de las categorías que separan los tickers: domesticos, international, ETF
*3. Prescindir de dichas categorías para ordenar los tickers en una lista única.
*4. Cuando se compra en diferentes fechas cantidades de un mismo ticker, con quotation diferente, comprobar que el cálculo de plusvalia es correcto. Mostar el cálculo segregado y junto
*5. Para los ETF dar el mismo tratamiento que para las acciones: Momentum, bullish, LR50d slope, etc.
*6.Para los tickers Unclassified (Domestic, etc) ver explicación.
*7. Performance Index: especificar si explica el desarrollo de la plusvalia o del total de la cartera. Hacer los dos en el mismo gráfico.
*8. En Baskets el diseño de medidas es más extenso que en Holdings, incluye más medidas como R1M, Momentum, etc hacerlo común con todas las medidas.
*9. En Baskets Extraer y ordenar sucesivas extracciones. Ej. Ordenar por momentum y un filtro de momentum trabajarlo ordenando RSI…
*10. Baskets, añadir como Benchmark las carteras con su título, integrando los valores presentes y los pasados ya vendidos, diferenciandolos…
*11. En baskets poner los indicadores en rojo o verde para toda la lista incluidos los indices.
*12. En los tickers identificar el Indice al que pertenecen
*13. Performance,compare with: Indices y Baskets: separar visualmente los grupos
*14, BCR Basket Chronological Reappraisal, evolución en el tiempo de un índice health por cada basket, ordenados por ranking presente, o por promedios móviles del ranking. TTRR Through Time Recorded Ranking
*15. Establecimiento del drift por basket y por tickers, similar al del Trading, para ver si se acerca al target (30% up o así) y la velocidad de acercamiento.
*16. Añadir "Mercado" e "Interés" a los Basket, Benchmark. Def "Personal" y "Curated" Cfr ToDo file
*17. Three steps attrition process: Asistrader, Results €, Trading View positioning
*18. Indicador Health en KPI de Portfolio y basket
*19, Meter Unrealized por ticket: valoración por parámetros por health, añadiendo unrealized
*20.En holdings Generar Health, y columna para meter a mano -2>>+2 de TradView
21. Gestion de Fondos a la venta con Realizad positivo y negativo, Fifo base


- tener codigo isin, y codigo de tradingview en suma a los códigos de yahoo finance actuales
- mejorar más aún entre indices/benchmarks y baskets en la gráfica de performance
- en la tabla de Baskets se quiere tener el país al que pertenece un instrumento, y añadir una descripción del instrumento que sea visible mediante una interacción de usuario
- en la tabla de holdings se quiere tener una columna libre para asignar a cada instrumento una valoración subjetiva ([-2, -1, 0, 1, 2]) que estará basada en un análisis manual
- obtener una medida similar al drift (aunque tenga que ser con un objetivo sintético) el objetivo de esta medida era en definitiva ver si se estaba girando el trade antes de llegar a su target, en este caso sería una medida más para decidir si es momento de deshacerse de una acción por haberse agotado su potencial alcista en el plazo medio (del año)
- traer indicador Health
    - hacer BCR y TTRR
- gestion de fondos (tener tb el realized gain)
- se quiere un historial de portfolios para ver como hubieran evolucionado las carteras de no haber realizado ciertas operaciones


1. Get ISIN code, and tradingview code for every Instrument and allow to filter and search by them too
    - have the data in our service
    - adapt asistrader
2. Improve visual separation between benchmark and basket chips aboce the performance chart 
3. Baskets Table: 
    - add country a Benchmark belongs to,
    - add a description accessible via an interaction, be it hover or click, perhaps add a info icon
    - Improve discoverability of the Baskets detail view
4. Holdings Table:
    - add a new editable column for a manual score with possible values [-2, -1, 0, 1, 2]
5. Health Indicator:
    - we have a screening score, we want to use its technical part as a "health" score for our holdings and our baskets, this would be added as a new kpi / column on both tables (portfolio holdings and baskets)
6. BCR and TTRR for both baskets and Holdings we want to generate a daily history of their score, then create a chart that displays all (at least the first N of them, but expandable) instruments / baskets ordered by health score on the y axis with the names on the right side and the x axis being dates through time up until today with today on the rightmost end. The intention is to have a line for each of the instruments / baskets so their performance on the ranking is visible. It would be useful being able to highlight some of them by clicking on their name on the right column.
7. Funds management:
    - after seeing how the Lots are used to compute the Holdings values, the next step has been to ask for the unrealized gain and for what happens as the Lots are sold, it was a great choice to use FIFO for the sales, we keep that 100%. Im seeing a pattern of wanting to audit more and more, for this i want us to use event sourcing similar to what we did in the funds management for the trading part. The idea is to have a source of truth instead of storing views, which is what the users would make us tend to do with their successive requests. In terms of what the initial funds would be... This raises the question of the inflow and outflow events, which would also need to exist (its a bit of pity that it introduces extra friction when creating a new portfolio)





**** ISIN and TradingView Code
 TradingView's search and lookup endpoints work technically, returning the exact EXCHANGE:SYMBOL plus ISIN. But they're internal, undocumented endpoints, and TradingView's terms (§12a) forbid automated queries to them without written consent. I don't recommend building on them, not even in a one-off script.
- yfinance .isin is broken. It scrapes a Business Insider endpoint that now returns 404, and it returns - for AAPL, SAN.MC and IWDA.AS.
- OpenFIGI doesn't return ISINs. It accepts an ISIN as input, so it can only cross-check an ISIN we already have.
- Official exchange listing files do map symbol to ISIN: Euronext (Paris, Amsterdam, Brussels, Lisbon, Milan, Oslo, Dublin) publishes a CSV, and Xetra publishes an "all tradable instruments" CSV. BME, LSE and SIX publish lists too (unverified). There is no free US source, because CUSIPs are licensed.
- TradingView codes can be derived from a table of Yahoo suffix → prefix (.MC→BME, .DE→XETR, .AS/.PA/.BR/.LS→EURONEXT, .L→LSE…), plus Yahoo's exchange code for US listings (NMS→NASDAQ, NYQ→NYSE, PCX→AMEX). Exceptions:
  - Share classes need separator fixes: BRK-B→NYSE:BRK.B, VOLV-B.ST→OMXSTO:VOLV_B.
  - Indices need a hand-kept table: ^IBEX→BME:IBC, ^GSPC→SP:SPX, and so on.

So the proposal for a Tickbase script, run on demand, that fills in and checks these values:
- TradingView code is derived from the table, with the US prefix taken from Yahoo's exchange code, which Tickbase would start storing.
- ISIN comes from the official exchange files where they exist. Each one is cross-checked with OpenFIGI (ISIN + exchange → the expected ticker) and with the ISIN check digit.
- Gaps (US stocks, indices, mismatches) are listed in the script's report and filled through the manual override.
- Spot-checking TradingView codes: each code becomes a link that opens TradingView's chart. That's ordinary human use of the site, and the users will notice a broken link right away.


*1. Add Exchange as a new column
*2. Add Kind as a filterable property on baskets
*3. Add Filtering to BCR
    - at least kind and market
*4. Add Annualized TIR to the Performance graph
*5. Add New Category for Instrument Groups based on the group analysis that we have in an excel
*6. Add CSV Import to Baskets
    - when creating a new one
    - to add to an already created one
*7. Create a measure resembling the Drift indicator we have for trading
*8. S!! Increase time horizon for all instruments in tickbase
*9. XIRR shouldnt be higher than simple TIR?


1. Splits support
2. Solve Quotes being loaded current when we could get away with last close or hourly for most cases
3. Payout calculator
4. Time machine radar
5. check grading vigor threshold
6. Check availability and sense of beta indicator
7. Extend Number of Stocks on tickbase to as many instruments as makes sense
7. Backtesting service
    - calculate new properties for each ticker: sensitivity to macro indicators
9. S!! Start backups on S3 or similar for both tickbase and asistrader