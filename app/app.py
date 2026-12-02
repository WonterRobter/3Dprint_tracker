import os
import math
from datetime import datetime, date, timedelta
from flask import Flask, request, jsonify, send_from_directory
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__, static_folder='static')

db_user = os.environ.get('DB_USER', 'printuser')
db_pass = os.environ.get('DB_PASSWORD', '3Dprint')
db_host = os.environ.get('DB_HOST', 'mariadb')
db_name = os.environ.get('DB_NAME', 'print_tracker')

app.config['SQLALCHEMY_DATABASE_URI'] = f"mysql+pymysql://{db_user}:{db_pass}@{db_host}/{db_name}"
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)

# Dichtheid per materiaal (g/cm³)
DICHTHEID = {
    'PLA': 1.24,
    'PLA+': 1.24,
    'PETG': 1.27,
    'ABS': 1.04,
    'TPU': 1.21,
    'LW-PLA': 0.65
}

def bereken_meters(gewicht_gram, diameter_mm, materiaal):
    dichtheid = DICHTHEID.get(materiaal, 1.24)
    volume_cm3 = gewicht_gram / dichtheid
    doorsnede_cm2 = math.pi * ((diameter_mm / 20.0) ** 2)
    return volume_cm3 / (doorsnede_cm2 * 100.0)

def bereken_gram(lengte_meter, diameter_mm, materiaal):
    dichtheid = DICHTHEID.get(materiaal, 1.24)
    doorsnede_cm2 = math.pi * ((diameter_mm / 20.0) ** 2)
    volume_cm3 = lengte_meter * 100.0 * doorsnede_cm2
    return volume_cm3 * dichtheid

# --- DATABASE MODELLEN ---
class Printer(db.Model):
    __tablename__ = 'printers'
    id = db.Column(db.Integer, primary_key=True)
    naam = db.Column(db.String(100), nullable=False)
    verbruik_watt = db.Column(db.Integer, default=120)

    aankoopprijs = db.Column(db.Float, default=200.0)
    aankoopdatum = db.Column(db.Date, nullable=False, default=date.today)
    vaste_kosten_jaar = db.Column(db.Float, default=5.0)
    onderhoud_jaar = db.Column(db.Float, default=10.0)
    beschikbare_uren_jaar = db.Column(db.Float, default=3000.0)
    benuttingsgraad_pct = db.Column(db.Float, default=40.0)
    consumables_per_uur = db.Column(db.Float, default=0.05)
    machinekost_per_uur = db.Column(db.Float, default=0.0863)

    def bereken_machinekost(self):
        dagen = (date.today() - self.aankoopdatum).days
        jaren_in_gebruik = max(dagen / 365.25, 1.0)
        jaarlijkse_afschrijving = (self.aankoopprijs / jaren_in_gebruik) + self.vaste_kosten_jaar + self.onderhoud_jaar
        effectieve_uren = max(self.beschikbare_uren_jaar * (self.benuttingsgraad_pct / 100.0), 1.0)
        return (jaarlijkse_afschrijving / effectieve_uren) + self.consumables_per_uur

class Filament(db.Model):
    __tablename__ = 'filaments'
    id = db.Column(db.Integer, primary_key=True)
    naam = db.Column(db.String(150), nullable=False)
    materiaal = db.Column(db.String(50), default='PLA')
    diameter = db.Column(db.Float, default=1.75)
    gewicht_rol_gram = db.Column(db.Integer, default=1000)
    spoel_gewicht_gram = db.Column(db.Float, default=200.0)
    resterend_gram = db.Column(db.Float, default=1000.0)
    prijs_per_rol = db.Column(db.Float, nullable=False)
    actief = db.Column(db.Boolean, default=True)

class PrintJob(db.Model):
    __tablename__ = 'prints'
    id = db.Column(db.Integer, primary_key=True)
    naam = db.Column(db.String(150), nullable=False)
    aantal = db.Column(db.Integer, default=1)
    gewicht_gram = db.Column(db.Float, nullable=False)
    lengte_meter = db.Column(db.Float, default=0.0)
    duur_minuten = db.Column(db.Integer, nullable=False)
    datum = db.Column(db.Date, default=datetime.utcnow)

    printer_id = db.Column(db.Integer, db.ForeignKey('printers.id'), nullable=False)
    filament_id = db.Column(db.Integer, db.ForeignKey('filaments.id'), nullable=False)

    elektra_tarief_kwh = db.Column(db.Float, default=0.30)
    marge_procent = db.Column(db.Float, default=25.0)

    kosten_filament = db.Column(db.Float, nullable=False)
    kosten_elektra = db.Column(db.Float, nullable=False)
    kosten_machine = db.Column(db.Float, nullable=False)
    totale_kostprijs = db.Column(db.Float, nullable=False)
    verkoopprijs = db.Column(db.Float, nullable=False)

    printer = db.relationship('Printer', backref='prints')
    filament = db.relationship('Filament', backref='prints')

@app.route('/')
def index():
    return send_from_directory('static', 'index.html')

# --- API: ALLES OPHALEN ---
@app.route('/api/data', methods=['GET'])
def get_all_data():
    printers = Printer.query.all()
    filaments = Filament.query.order_by(Filament.actief.desc(), Filament.naam.asc()).all()
    prints = PrintJob.query.order_by(PrintJob.datum.desc(), PrintJob.id.desc()).all()

    unieke_dagen = len(set(j.datum for j in prints))
    totaal_uren = sum(j.duur_minuten for j in prints) / 60.0
    gem_uren_per_dag = (totaal_uren / unieke_dagen) if unieke_dagen > 0 else 0.0

    return jsonify({
        'stats': {
            'unieke_dagen': unieke_dagen,
            'gem_uren_per_dag': round(gem_uren_per_dag, 2)
        },
        'printers': [{
            'id': p.id,
            'naam': p.naam,
            'verbruik_watt': p.verbruik_watt,
            'aankoopprijs': p.aankoopprijs,
            'aankoopdatum': p.aankoopdatum.strftime('%d-%m-%Y'),
            'aankoopdatum_iso': p.aankoopdatum.strftime('%Y-%m-%d'),
            'vaste_kosten_jaar': p.vaste_kosten_jaar,
            'onderhoud_jaar': p.onderhoud_jaar,
            'beschikbare_uren_jaar': p.beschikbare_uren_jaar,
            'benuttingsgraad_pct': p.benuttingsgraad_pct,
            'consumables_per_uur': p.consumables_per_uur,
            'machinekost_per_uur': round(p.machinekost_per_uur, 4)
        } for p in printers],
        'filaments': [{
            'id': f.id,
            'naam': f.naam,
            'materiaal': f.materiaal,
            'diameter': f.diameter,
            'gewicht_rol_gram': f.gewicht_rol_gram,
            'spoel_gewicht_gram': f.spoel_gewicht_gram,
            'totaal_gewicht_gram': round(f.resterend_gram + f.spoel_gewicht_gram, 1),
            'resterend_gram': round(f.resterend_gram, 1),
            'resterend_meter': round(bereken_meters(f.resterend_gram, f.diameter, f.materiaal), 1),
            'prijs_per_rol': f.prijs_per_rol,
            'actief': f.actief
        } for f in filaments],
        'prints': [{
            'id': j.id,
            'naam': j.naam,
            'aantal': j.aantal,
            'gewicht_gram': round(j.gewicht_gram, 2),
            'lengte_meter': round(j.lengte_meter, 2),
            'duur_minuten': j.duur_minuten,
            'datum': j.datum.strftime('%d-%m-%Y'),
            'datum_iso': j.datum.strftime('%Y-%m-%d'),
            'printer_id': j.printer_id,
            'filament_id': j.filament_id,
            'printer_naam': j.printer.naam,
            'filament_naam': j.filament.naam,
            'elektra_tarief_kwh': j.elektra_tarief_kwh,
            'marge_procent': j.marge_procent,
            'kosten_filament': round(j.kosten_filament, 2),
            'kosten_elektra': round(j.kosten_elektra, 2),
            'kosten_machine': round(j.kosten_machine, 2),
            'totale_kostprijs': round(j.totale_kostprijs, 2),
            'verkoopprijs': round(j.verkoopprijs, 2)
        } for j in prints]
    })

# --- API: PRINTS ---
@app.route('/api/prints', methods=['POST'])
def add_print():
    d = request.json
    lengte_meter = float(d['lengte_meter'])
    duur_minuten = (int(d.get('uren', 0)) * 60) + int(d.get('minuten', 0))
    duur_uren = duur_minuten / 60.0
    datum = datetime.strptime(d['datum'], '%Y-%m-%d').date() if d.get('datum') else datetime.utcnow().date()

    printer = Printer.query.get_or_404(int(d['printer_id']))
    filament = Filament.query.get_or_404(int(d['filament_id']))

    elektra_tarief = float(d.get('elektra_tarief', 0.30))
    marge_procent = float(d.get('marge_procent', 25.0))

    gewicht_gram = bereken_gram(lengte_meter, filament.diameter, filament.materiaal)
    kosten_filament = (gewicht_gram / filament.gewicht_rol_gram) * filament.prijs_per_rol
    kosten_elektra = duur_uren * (printer.verbruik_watt / 1000.0) * elektra_tarief
    kosten_machine = duur_uren * printer.machinekost_per_uur
    totale_kostprijs = kosten_filament + kosten_elektra + kosten_machine
    verkoopprijs = totale_kostprijs * (1 + (marge_procent / 100.0))

    nieuwe_print = PrintJob(
        naam=d['naam'],
        aantal=int(d.get('aantal', 1)),
        gewicht_gram=gewicht_gram,
        lengte_meter=lengte_meter,
        duur_minuten=duur_minuten,
        datum=datum,
        printer_id=printer.id,
        filament_id=filament.id,
        elektra_tarief_kwh=elektra_tarief,
        marge_procent=marge_procent,
        kosten_filament=kosten_filament,
        kosten_elektra=kosten_elektra,
        kosten_machine=kosten_machine,
        totale_kostprijs=totale_kostprijs,
        verkoopprijs=verkoopprijs
    )

    filament.resterend_gram = max(0.0, filament.resterend_gram - gewicht_gram)

    db.session.add(nieuwe_print)
    db.session.commit()
    return jsonify({'status': 'ok'}), 201

@app.route('/api/prints/<int:id>', methods=['PUT'])
def edit_print(id):
    job = PrintJob.query.get_or_404(id)
    d = request.json

    # 1. Oude voorraad terugzetten
    job.filament.resterend_gram += job.gewicht_gram

    # 2. Nieuwe waarden ophalen
    lengte_meter = float(d['lengte_meter'])
    duur_minuten = (int(d.get('uren', 0)) * 60) + int(d.get('minuten', 0))
    duur_uren = duur_minuten / 60.0
    datum = datetime.strptime(d['datum'], '%Y-%m-%d').date() if d.get('datum') else job.datum

    printer = Printer.query.get_or_404(int(d['printer_id']))
    filament = Filament.query.get_or_404(int(d['filament_id']))
    elektra_tarief = float(d.get('elektra_tarief', 0.30))
    marge_procent = float(d.get('marge_procent', 25.0))

    gewicht_gram = bereken_gram(lengte_meter, filament.diameter, filament.materiaal)

    # 3. Herberekenen
    job.naam = d['naam']
    job.aantal = int(d.get('aantal', 1))
    job.lengte_meter = lengte_meter
    job.gewicht_gram = gewicht_gram
    job.duur_minuten = duur_minuten
    job.datum = datum
    job.printer_id = printer.id
    job.filament_id = filament.id
    job.elektra_tarief_kwh = elektra_tarief
    job.marge_procent = marge_procent

    job.kosten_filament = (gewicht_gram / filament.gewicht_rol_gram) * filament.prijs_per_rol
    job.kosten_elektra = duur_uren * (printer.verbruik_watt / 1000.0) * elektra_tarief
    job.kosten_machine = duur_uren * printer.machinekost_per_uur
    job.totale_kostprijs = job.kosten_filament + job.kosten_elektra + job.kosten_machine
    job.verkoopprijs = job.totale_kostprijs * (1 + (marge_procent / 100.0))

    # 4. Nieuwe voorraad aftrekken
    filament.resterend_gram = max(0.0, filament.resterend_gram - gewicht_gram)

    db.session.commit()
    return jsonify({'status': 'updated'})

@app.route('/api/prints/<int:id>', methods=['DELETE'])
def delete_print(id):
    job = PrintJob.query.get_or_404(id)
    job.filament.resterend_gram += job.gewicht_gram
    db.session.delete(job)
    db.session.commit()
    return jsonify({'status': 'deleted'})

# --- API: FILAMENTS ---
@app.route('/api/filaments', methods=['POST'])
def add_filament():
    d = request.json
    max_gewicht = int(d.get('gewicht_rol_gram', 1000))
    spoel_gewicht = float(d.get('spoel_gewicht_gram', 200))

    if d.get('totaal_gewicht_gram') not in (None, ''):
        resterend = max(0.0, float(d['totaal_gewicht_gram']) - spoel_gewicht)
    else:
        resterend = float(max_gewicht)

    rol = Filament(
        naam=d['naam'],
        materiaal=d.get('materiaal', 'PLA'),
        diameter=float(d.get('diameter', 1.75)),
        gewicht_rol_gram=max_gewicht,
        spoel_gewicht_gram=spoel_gewicht,
        resterend_gram=resterend,
        prijs_per_rol=float(d['prijs_per_rol'])
    )
    db.session.add(rol)
    db.session.commit()
    return jsonify({'status': 'ok'}), 201

@app.route('/api/filaments/<int:id>', methods=['PUT'])
def edit_filament(id):
    rol = Filament.query.get_or_404(id)
    d = request.json

    rol.naam = d['naam']
    rol.materiaal = d.get('materiaal', rol.materiaal)
    rol.diameter = float(d.get('diameter', rol.diameter))
    rol.gewicht_rol_gram = int(d.get('gewicht_rol_gram', rol.gewicht_rol_gram))
    rol.spoel_gewicht_gram = float(d.get('spoel_gewicht_gram', rol.spoel_gewicht_gram))
    rol.prijs_per_rol = float(d.get('prijs_per_rol', rol.prijs_per_rol))

    if d.get('totaal_gewicht_gram') not in (None, ''):
        rol.resterend_gram = max(0.0, float(d['totaal_gewicht_gram']) - rol.spoel_gewicht_gram)

    db.session.commit()
    return jsonify({'status': 'updated'})

@app.route('/api/filaments/<int:id>/toggle', methods=['POST'])
def toggle_filament(id):
    rol = Filament.query.get_or_404(id)
    rol.actief = not rol.actief
    db.session.commit()
    return jsonify({'status': 'ok'})

# --- API: PRINTERS ---
@app.route('/api/printers', methods=['POST'])
def add_printer():
    d = request.json
    aankoopdatum = datetime.strptime(d['aankoopdatum'], '%Y-%m-%d').date() if d.get('aankoopdatum') else date.today()

    printer = Printer(
        naam=d['naam'],
        verbruik_watt=int(d.get('verbruik_watt', 120)),
        aankoopprijs=float(d.get('aankoopprijs', 200.0)),
        aankoopdatum=aankoopdatum,
        vaste_kosten_jaar=float(d.get('vaste_kosten_jaar', 5.0)),
        onderhoud_jaar=float(d.get('onderhoud_jaar', 10.0)),
        beschikbare_uren_jaar=float(d.get('beschikbare_uren_jaar', 3000.0)),
        benuttingsgraad_pct=float(d.get('benuttingsgraad_pct', 40.0)),
        consumables_per_uur=float(d.get('consumables_per_uur', 0.05))
    )
    printer.machinekost_per_uur = printer.bereken_machinekost()
    db.session.add(printer)
    db.session.commit()
    return jsonify({'status': 'ok'}), 201

@app.route('/api/printers/<int:id>', methods=['PUT'])
def edit_printer(id):
    printer = Printer.query.get_or_404(id)
    d = request.json

    printer.naam = d['naam']
    printer.verbruik_watt = int(d.get('verbruik_watt', printer.verbruik_watt))
    printer.aankoopprijs = float(d.get('aankoopprijs', printer.aankoopprijs))
    if d.get('aankoopdatum'):
        printer.aankoopdatum = datetime.strptime(d['aankoopdatum'], '%Y-%m-%d').date()
    printer.vaste_kosten_jaar = float(d.get('vaste_kosten_jaar', printer.vaste_kosten_jaar))
    printer.onderhoud_jaar = float(d.get('onderhoud_jaar', printer.onderhoud_jaar))
    printer.beschikbare_uren_jaar = float(d.get('beschikbare_uren_jaar', printer.beschikbare_uren_jaar))
    printer.benuttingsgraad_pct = float(d.get('benuttingsgraad_pct', printer.benuttingsgraad_pct))
    printer.consumables_per_uur = float(d.get('consumables_per_uur', printer.consumables_per_uur))

    printer.machinekost_per_uur = printer.bereken_machinekost()
    db.session.commit()
    return jsonify({'status': 'updated'})

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(host='0.0.0.0', port=5000, debug=True)