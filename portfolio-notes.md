# Portfolio Asistrader

##overview
 There are 5 modules
    1. input and tracking
        - we are being asked to also display the ISIN code
            - at the tables
            - if possible also on the inputs
    2. daily appraisal (por cada ticker y cartera / cesta)
        1. antiguedad en dias (promedio ponderado para cartera / cestas)
        2. valor del dia quotation * units 
        3. tir anualizado (valor ganado con la inversión y días que han pasado)
        4. valor a futuro a tir presente
            tienes en la cartera de hoy y te está dando tir de 10%
                calcula dentro de un año cuanto valdrá capitalizando al TIR presente
                responder a: dentro de un año qué dinero voy a tener para seguir invirtiendo
        5. calculamos cada dia por cada valor y cartera / cesta un TIR anualizado. 
            Este se calcula cada día generando un histórico. De estos histórico se derivan medias móviles para el payout / milking. 
            Se quiere promediar
                de todos los días
                200 dias
                50 días
                20 días 
                5 días
    3. milking (payout)
            En cuanto al payout, ya con los promedios móviles del punto anterior
            (Si está bajista se tendría un sesgo a promedios recientes)
            (Si está alcista se tenrá un sesgo a promedio distantes)
            Hay un coeficiente llamado "leeway payout" (de seguridad dice alguien)
                es la fracción del retorno estimado por promedios de tir (sea el caso alcista o bajista) que se puede tomar
                por ejemplo: se determina una rentabilidad promedio del 20% y el leeway_payout es del 50%, entonces se podría retirar un 10% anual
            Hay un "plusvalía de cartera"
                Promedio alcista/bajista * saldo resultado actual (cuanto hay invertido)
    4. disposal / purchase (transactions / rebalancing )
        - the user is asking to be able to look at the transactions filtered by day as well (perhaps a day filter on the transactions table would do)
        - also to filter between 2 days both days inclusive (this could be a second date input, that has no value by default)
    5. screening / radar
        - we need baskets
            - by sector
            - by country / location
        - baskets need multisorting on the table
        - curated baskets (trading view seems to have many baskets already) (we have a synthetic ticker we make for each basket)
            - sector
            - country 
            - exchange
        - being able to graph the synthetic baskets value to check their relative tendencies
            

## concepts

    weighted Average Momentum 1y 6M 3M 1M (might need a better name)
       it takes the %change in price for 1y 6 months 3 months and 1 month and computes a weighted average for a given stock/ticker

    through time recorded ranking TTRR
        keep a history of each stock/tickers ranking based on a synthetic score such as the one we have for the standard asistrader screening
        This ranking is done on all the available tickers
           ** dev notest **:  we might generate this from the current market data, but also perhaps keep the latest calculations, perhaps these values can be stored at the same time as we store the market data in an ETL

    Synthetic Score - perhaps we can recycle what we have for the legacy asistrader

    Promedio de cartera 
        puede ser alcista o bajista
        se calcula a partir de las medias moviles de los TIR anualizados que se calculan para cada ticker / cartera / cesta. Promedios de: todos los dias, 200 dias, 50 dias, 20 dias, 5 dias.
        si es alcista se da más peso a las medias moviles largas
        si es bajista al contrario
        Este promedio se usa para calcular el payout / milking


## lessons

    We want to focus on the radar / screening above other aspects since we consider the added value is in being able to find the winners to add to a portfolio, then on a secondary basis we will deal with the tracking of the portfolio and 
