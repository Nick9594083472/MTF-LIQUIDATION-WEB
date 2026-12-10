import pandas as pd
import numpy as np

from flask import Flask, render_template, request, jsonify

app = Flask(__name__)


# ==========================================
# 1. ORIGINAL CSV LOCATION
# ==========================================

CSV_PATH = (
    r'N:\Neo Risk\2022-2023\PYTHON CODES'
    r'\PILOT TESTING WEB PROJECT\OUTPUT'
    r'\MTF_LIQUIDATION_OUTPUT.CSV'
)


# ==========================================
# 2. READ ORIGINAL CSV
# ==========================================

def read_data():

    df = pd.read_csv(
        CSV_PATH,
        dtype={'Client Code': str},
        low_memory=False
    )

    df['Client Code'] = (
        df['Client Code']
        .astype(str)
        .str.strip()
    )

    numeric_cols = [
        'Quantity',
        'Value',
        'BEP',
        'LTP',
        'Margin %',
        'Margin Requiremet',
        'MTM',
        'Net Margin'
    ]

    for col in numeric_cols:

        df[col] = pd.to_numeric(
            df[col],
            errors='coerce'
        )

    return df


# ==========================================
# 3. LIQUIDATION CALCULATION
# ==========================================

def calculate_liquidation(data, live_margin=None):

    data = data.copy()

    # Use manual margin if entered
    # Otherwise use original Net Margin

    if live_margin is None:

        data['FINAL NET MARGIN'] = (
            data['Net Margin']
        )

    else:

        data['FINAL NET MARGIN'] = live_margin

    # ======================================
    # MARGIN RELEASE PER SHARE
    # ======================================

    data['MGN RELEASE PER SHARE'] = (
        data['LTP'] * data['Margin %']
    )

    # ======================================
    # SORT BY HIGHEST MARGIN REQUIREMENT
    # ======================================

    data = data.sort_values(
        ['Client Code', 'Margin Requiremet'],
        ascending=[True, False],
        kind='stable'
    ).reset_index(drop=True)

    # ======================================
    # RELEASE CAPACITY
    # ======================================

    data['RELEASE CAPACITY'] = np.where(
        data['MTM'] > 0,
        data['Margin Requiremet'] + data['MTM'],
        data['Margin Requiremet']
    )

    data['RELEASE CAPACITY'] = (
        data['RELEASE CAPACITY']
        .clip(lower=0)
        .fillna(0)
    )

    # ======================================
    # SHORTFALL
    # ======================================

    data['SHORTFALL'] = (
        -data['FINAL NET MARGIN']
    ).clip(lower=0)

    # ======================================
    # CUMULATIVE CAPACITY
    # ======================================

    data['CUMULATIVE CAPACITY'] = (
        data.groupby('Client Code')['RELEASE CAPACITY']
        .cumsum()
    )

    # ======================================
    # PREVIOUS CAPACITY
    # ======================================

    data['PREVIOUS CAPACITY'] = (
        data['CUMULATIVE CAPACITY']
        - data['RELEASE CAPACITY']
    )

    # ======================================
    # ALLOCATION
    # ======================================

    data['ALLOCATION'] = np.minimum(
        data['RELEASE CAPACITY'],
        (
            data['SHORTFALL']
            - data['PREVIOUS CAPACITY']
        ).clip(lower=0)
    )

    # ======================================
    # BALANCE
    # ======================================

    data['BALANCE'] = (
        data['SHORTFALL']
        - data.groupby('Client Code')['ALLOCATION'].cumsum()
    ).clip(lower=0)

    # ======================================
    # LIQUIDATION QUANTITY
    # ======================================

    release = data['MGN RELEASE PER SHARE']

    qty = np.where(
        release > 0,
        np.floor(
            data['ALLOCATION']
            / release.replace(0, np.nan)
            + 0.5
        ),
        0
    )

    data['LIQ QTY'] = np.minimum(
        data['Quantity'],
        qty
    )

    data['LIQ QTY'] = (
        data['LIQ QTY']
        .fillna(0)
        .clip(lower=0)
        .astype(int)
    )

    return data


# ==========================================
# 4. WEBSITE HOME PAGE
# ==========================================

@app.route('/')
def home():

    return render_template('index.html')


# ==========================================
# 5. CLIENT SEARCH
# ==========================================

@app.route('/search', methods=['POST'])
def search_client():

    try:

        request_data = request.get_json(silent=True)

        if not isinstance(request_data, dict):

            return jsonify({
                'error': 'Invalid request'
            }), 400

        client = str(
            request_data.get('client', '')
        ).strip()

        live_margin = request_data.get(
            'live_margin'
        )

        if not client:

            return jsonify({
                'error': 'Please enter Client Code'
            }), 400

        # ==================================
        # READ FRESH ORIGINAL CSV
        # ==================================

        df = read_data()

        client_data = df[
            df['Client Code'] == client
        ].copy()

        if client_data.empty:

            return jsonify({
                'error': 'CLIENT NOT FOUND'
            }), 404

        # ==================================
        # VALIDATE LIVE NET MARGIN
        # ==================================

        if live_margin is None or live_margin == '':

            live_margin = None

        else:

            try:

                live_margin = float(live_margin)

                if not np.isfinite(live_margin):
                    raise ValueError()

            except (ValueError, TypeError):

                return jsonify({
                    'error': 'Invalid Live Net Margin'
                }), 400

        # ==================================
        # TEMPORARY CALCULATION
        # ==================================

        result = calculate_liquidation(
            client_data,
            live_margin
        )

        # ==================================
        # FINAL DISPLAY COLUMNS
        # ==================================

        columns = [
            'Client Code',
            'Exchange',
            'Symbol',
            'Series',
            'Quantity',
            'Value',
            'BEP',
            'LTP',
            'Margin %',
            'Margin Requiremet',
            'MTM',
            'MGN RELEASE PER SHARE',
            'Net Margin',
            'FINAL NET MARGIN',
            'SHORTFALL',
            'ALLOCATION',
            'BALANCE',
            'LIQ QTY'
        ]

        result = result[columns].copy()

        # ==================================
        # CLEAN MISSING VALUES
        # ==================================

        result = result.replace(
            [np.inf, -np.inf],
            np.nan
        )

        result = result.astype(object).where(
            pd.notna(result),
            None
        )

        # ==================================
        # CLIENT SUMMARY
        # ==================================

        original_margin = client_data[
            'Net Margin'
        ].iloc[0]

        final_margin = result[
            'FINAL NET MARGIN'
        ].iloc[0]

        shortfall = result[
            'SHORTFALL'
        ].iloc[0]

        balance = result[
            'BALANCE'
        ].iloc[-1]

        summary = {

            'client': client,

            'original_margin': (
                float(original_margin)
                if pd.notna(original_margin)
                else None
            ),

            'live_margin': live_margin,

            'final_margin': (
                float(final_margin)
                if final_margin is not None
                else None
            ),

            'shortfall': (
                float(shortfall)
                if shortfall is not None
                else None
            ),

            'allocation': float(
                result['ALLOCATION'].sum()
            ),

            'balance': (
                float(balance)
                if balance is not None
                else None
            ),

            'liq_qty': int(
                result['LIQ QTY'].sum()
            )
        }

        # ==================================
        # RETURN RESULTS TO WEBSITE
        # ==================================

        return jsonify({

            'summary': summary,

            'columns': columns,

            'records': result.to_dict(
                orient='records'
            )

        })

    except Exception:

        app.logger.exception(
            "Client search failed"
        )

        return jsonify({
            'error': 'Unable to calculate. Check server logs.'
        }), 500


# ==========================================
# 6. START WEBSITE WITHOUT WAITRESS
# ==========================================

if __name__ == '__main__':

    print("===================================")
    print("MTF LIQUIDATION WEBSITE STARTED")
    print("===================================")

    print("Open: http://127.0.0.1:8080")

    app.run(
        host='127.0.0.1',
        port=8080,
        debug=False
    )