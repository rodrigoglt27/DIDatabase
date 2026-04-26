import streamlit as st
import pandas as pd
import folium
from streamlit_folium import st_folium
import os
import requests
from bs4 import BeautifulSoup
import ezdxf
import pyproj
import simplekml
import aspose.cad as cad
from io import BytesIO
import json
import base64
from datetime import datetime

# --- CONFIGURAÇÃO DA PÁGINA ---
st.set_page_config(
    page_title="IDEMA Pro - Engenharia & Dados Ambientais",
    page_icon="🌍",
    layout="wide",
    initial_sidebar_state="expanded",
)

# --- ESTILIZAÇÃO CUSTOMIZADA (Aesthetics) ---
def local_css():
    st.markdown("""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@400;700&family=Inter:wght@300;400;600&display=swap');
        
        :root {
            --primary-color: #00f2ff;
            --secondary-color: #006aff;
            --bg-color: #0a0b10;
            --card-bg: rgba(255, 255, 255, 0.05);
            --glass-border: rgba(255, 255, 255, 0.1);
        }

        .main {
            background-color: var(--bg-color);
            color: #ffffff;
            font-family: 'Inter', sans-serif;
        }

        h1, h2, h3 {
            font-family: 'Orbitron', sans-serif;
            color: var(--primary-color) !important;
            text-transform: uppercase;
            letter-spacing: 2px;
        }

        .stButton>button {
            width: 100%;
            border-radius: 10px;
            background: linear-gradient(45deg, var(--secondary-color), var(--primary-color));
            color: white;
            font-weight: 600;
            border: none;
            padding: 0.6rem 1rem;
            transition: all 0.3s ease;
            box-shadow: 0 4px 15px rgba(0, 242, 255, 0.3);
        }

        .stButton>button:hover {
            transform: translateY(-2px);
            box-shadow: 0 6px 20px rgba(0, 242, 255, 0.5);
        }

        .stTabs [data-baseweb="tab-list"] {
            gap: 10px;
            background-color: transparent;
        }

        .stTabs [data-baseweb="tab"] {
            background-color: var(--card-bg);
            border-radius: 8px 8px 0 0;
            color: white;
            padding: 10px 20px;
            border: 1px solid var(--glass-border);
        }

        .stTabs [aria-selected="true"] {
            background-color: var(--secondary-color) !important;
            border-bottom: 2px solid var(--primary-color) !important;
        }
        
        .card {
            background: var(--card-bg);
            padding: 2rem;
            border-radius: 20px;
            border: 1px solid var(--glass-border);
            backdrop-filter: blur(10px);
            margin-bottom: 1rem;
        }

        .metric-card {
            text-align: center;
            padding: 1rem;
            background: rgba(0, 242, 255, 0.05);
            border-radius: 15px;
            border-left: 4px solid var(--primary-color);
        }
        
        /* Modern Table Styling */
        div[data-testid="stDataFrame"] {
            background: var(--card-bg);
            border-radius: 15px;
            overflow: hidden;
            border: 1px solid var(--glass-border);
        }
        </style>
    """, unsafe_allow_html=True)

local_css()

# --- CLASSES E FUNÇÕES CORE ---

class CADConverter:
    def __init__(self):
        # Transforma de SIRGAS 2000 UTM (24S/25S) para WGS84
        self.wgs84 = pyproj.CRS("EPSG:4326")
        self.sirgas24 = pyproj.CRS("EPSG:31984")
        self.sirgas25 = pyproj.CRS("EPSG:31985")
        
        self.trans24 = pyproj.Transformer.from_crs(self.sirgas24, self.wgs84, always_xy=True)
        self.trans25 = pyproj.Transformer.from_crs(self.sirgas25, self.wgs84, always_xy=True)

    def dwg_to_dxf(self, dwg_content):
        try:
            input_stream = BytesIO(dwg_content)
            image = cad.Image.load(input_stream)
            dxf_options = cad.imageoptions.DxfOptions()
            output_stream = BytesIO()
            image.save(output_stream, dxf_options)
            return output_stream.getvalue()
        except Exception as e:
            st.error(f"Erro no Aspose.CAD: {e}")
            return None

    def process_cad(self, dxf_data, fuso="24S"):
        temp_file = "temp_render.dxf"
        with open(temp_file, "wb") as f:
            f.write(dxf_data)
        
        try:
            doc = ezdxf.readfile(temp_file)
            msp = doc.modelspace()
            transformer = self.trans24 if fuso == "24S" else self.trans25
            kml = simplekml.KML()
            
            points = []
            geometries = []

            for entity in msp:
                if entity.dxftype() in ('LWPOLYLINE', 'POLYLINE'):
                    pts = []
                    # Get points and transform
                    for p in entity.get_points():
                        lon, lat = transformer.transform(p[0], p[1])
                        pts.append((lon, lat))
                    
                    if pts:
                        poly = kml.newpolygon(name=f"Area_{entity.dxf.handle}")
                        poly.outerboundaryis = pts
                        poly.style.linestyle.color = simplekml.Color.cyan
                        poly.style.linestyle.width = 2
                        poly.style.polystyle.color = simplekml.Color.changealphaint(100, simplekml.Color.cyan)
                        geometries.append(pts)

                elif entity.dxftype() == 'POINT':
                    p = entity.dxf.location
                    lon, lat = transformer.transform(p[0], p[1])
                    kml.newpoint(name=f"Ponto_{entity.dxf.handle}", coords=[(lon, lat)])
                    points.append({"lat": lat, "lon": lon, "label": f"Ponto_{entity.dxf.handle}"})

            if os.path.exists(temp_file): os.remove(temp_file)
            return kml.kml(), points, geometries
        except Exception as e:
            if os.path.exists(temp_file): os.remove(temp_file)
            st.error(f"Erro ao ler DXF: {e}")
            return "", [], []

class IDEMAMiner:
    def __init__(self):
        self.base_url = "https://siga.idema.rn.gov.br/tecnico/"
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        })

    def login(self):
        login_url = f"{self.base_url}sessao/login_acao.php"
        data = {"login": "visitante", "senha": "visitante", "entrar": "Entrar"}
        try:
            r = self.session.post(login_url, data=data, timeout=15)
            return "sessao/index.php" in r.url or r.status_code == 200
        except:
            return False

    def search_processes(self, query):
        if not self.login():
            st.error("Falha na autenticação com o SIGA.")
            return []
            
        search_url = f"{self.base_url}processo/index_busca.php"
        params = {
            "opcao": "busca_simples",
            "valor": query
        }
        
        try:
            r = self.session.get(search_url, params=params)
            soup = BeautifulSoup(r.text, 'html.parser')
            table = soup.find('table', id='tabela_processos')
            
            results = []
            if table:
                rows = table.find('tbody').find_all('tr')
                for row in rows:
                    cols = row.find_all('td')
                    if len(cols) >= 6:
                        link_tag = cols[0].find('a')
                        proc_id = ""
                        if link_tag and 'processo_id=' in link_tag.get('href', ''):
                            proc_id = link_tag['href'].split('processo_id=')[-1].split('&')[0]
                        
                        item = {
                            "ID": proc_id,
                            "Numero": cols[0].get_text(strip=True),
                            "Cliente": cols[1].get_text(strip=True),
                            "Empreendimento": cols[2].get_text(strip=True),
                            "Fator": cols[3].get_text(strip=True),
                            "Data": cols[4].get_text(strip=True),
                            "Status": cols[5].get_text(strip=True),
                            "Geo": cols[6].get_text(strip=True) if len(cols) > 6 else "N/A",
                            "Link": f"https://siga.idema.rn.gov.br/tecnico/processo/index_detalhe.php?processo_id={proc_id}"
                        }
                        results.append(item)
            return results
        except Exception as e:
            st.error(f"Erro na mineração: {e}")
            return []

# --- UI COMPONENTS ---

def main():
    st.markdown("""
        <div style='display: flex; align-items: center; gap: 20px; margin-bottom: 30px;'>
            <div style='background: linear-gradient(45deg, #00f2ff, #006aff); width: 60px; height: 60px; border-radius: 12px; display: flex; align-items: center; justify-content: center; box-shadow: 0 0 20px rgba(0, 242, 255, 0.4);'>
                <span style='font-size: 30px;'>🌍</span>
            </div>
            <div>
                <h1 style='margin: 0; padding: 0;'>IDEMA PRO <span style='color:#00f2ff; font-size: 0.4em;'>ADVANCED ECO-RECON</span></h1>
                <p style='color: #888; font-family: "Inter", sans-serif; margin-top: -5px;'>Portal de Engenharia e Extração de Inteligência Ambiental</p>
            </div>
        </div>
    """, unsafe_allow_html=True)
    
    tabs = st.tabs(["🚀 Conversor CAD", "🔍 Minerador SIGA", "🗺️ Mapa Integrado", "📊 Dashboard"])

    cad_manager = CADConverter()
    miner = IDEMAMiner()

    # Tab 1: Conversor CAD
    with tabs[0]:
        col1, col2 = st.columns([1, 2])
        with col1:
            st.markdown("<div class='card'>", unsafe_allow_html=True)
            st.subheader("Importar Engenharia")
            uploaded_file = st.file_uploader("Upload .DWG ou .DXF", type=["dwg", "dxf"])
            fuso = st.selectbox("Sistema de Coordenadas (SIRGAS 2000)", ["24S", "25S"], help="RN Oriental: 25S | RN Central/Ocidental: 24S")
            
            convert_btn = st.button("EXTRAIR GEOMETRIAS")
            st.markdown("</div>", unsafe_allow_html=True)

        with col2:
            if uploaded_file and convert_btn:
                with st.status("Processando arquitetura...", expanded=True) as status:
                    st.write("Lendo arquivos binários...")
                    content = uploaded_file.read()
                    if uploaded_file.name.lower().endswith(".dwg"):
                        st.write("Convertendo DWG para DXF nativo...")
                        content = cad_manager.dwg_to_dxf(content)
                    
                    if content:
                        st.write("Projetando coordenadas UTM para WGS84...")
                        kml_data, points, geometries = cad_manager.process_cad(content, fuso)
                        
                        if kml_data:
                            st.success("Operação concluída!")
                            status.update(label="Processamento finalizado!", state="complete", expanded=False)
                            
                            st.download_button(
                                label="📥 Baixar KML para Google Earth",
                                data=kml_data,
                                file_name=f"{uploaded_file.name.split('.')[0]}_PROJETADO.kml",
                                mime="application/vnd.google-earth.kml+xml"
                            )
                            
                            # Store in session state
                            st.session_state['cad_points'] = points
                            st.session_state['cad_geoms'] = geometries
                            st.info(f"Geometrias Ativas: {len(geometries)} polígonos e {len(points)} pontos.")
                    else:
                        status.update(label="Falha na conversão", state="error")
            else:
                st.info("💡 Envie seu projeto CAD para visualizar no contexto ambiental.")

    # Tab 2: Minerador SIGA/IDEMA
    with tabs[1]:
        st.markdown("<div class='card'>", unsafe_allow_html=True)
        col_s1, col_s2 = st.columns([3, 1])
        with col_s1:
            search_query = st.text_input("Busca Global", placeholder="Município, CPF/CNPJ, Empreendedor ou Processo...")
        with col_s2:
            mine_btn = st.button("BUSCAR")
        st.markdown("</div>", unsafe_allow_html=True)

        if mine_btn or search_query:
            with st.spinner("Conectando ao banco de dados IDEMA..."):
                data = miner.search_processes(search_query)
                if data:
                    df = pd.DataFrame(data)
                    st.session_state['mined_data'] = df
                    
                    st.success(f"{len(df)} processos identificados.")
                    st.dataframe(df, use_container_width=True, column_config={
                        "Link": st.column_config.LinkColumn("Acesso Detalhado"),
                        "ID": None
                    })
                    
                    c_exp1, c_exp2 = st.columns(2)
                    csv = df.to_csv(index=False).encode('utf-8')
                    c_exp1.download_button("📂 Exportar CSV", csv, "extração_idema.csv", "text/csv")
                else:
                    st.warning("Nenhum registro encontrado para este termo.")

    # Tab 3: Mapa Integrado
    with tabs[2]:
        st.markdown("<div style='background:rgba(0,242,255,0.1); padding: 10px; border-radius: 10px; margin-bottom: 10px; border-left: 5px solid #00f2ff;'><b>Modo de Sobreposição:</b> Contextualizando CAD com restrições IDEMA.</div>", unsafe_allow_html=True)
        
        # Calculate center
        m_center = [-5.8, -35.2]
        if 'cad_points' in st.session_state and st.session_state['cad_points']:
            m_center = [st.session_state['cad_points'][0]['lat'], st.session_state['cad_points'][0]['lon']]
        
        m = folium.Map(location=m_center, zoom_start=12, tiles="cartodbdark_matter")
        
        # Add CAD Layers
        if 'cad_geoms' in st.session_state:
            fg_cad = folium.FeatureGroup(name="Projeto CAD (Usuário)")
            for geom in st.session_state['cad_geoms']:
                folium.Polygon(locations=[(p[1], p[0]) for p in geom], color="#00f2ff", weight=3, fill=True, fill_opacity=0.3).add_to(fg_cad)
            fg_cad.add_to(m)
        
        # Add IDEMA Layers (WMS)
        wms_layers = {
            "Unidades de Conservação": "idema:unidades_conservacao",
            "Dunas": "idema:dunas",
            "Zoneamento Mata Atlântica": "idema:zoneamento_mata_atlantica",
            "Cavernas": "idema:cavernas",
            "Áreas Quilombolas": "idema:areas_quilombolas"
        }
        
        for name, layer in wms_layers.items():
            folium.WmsTileLayer(
                url="http://geoserver.idema.rn.gov.br/geoserver/wms",
                layers=layer,
                name=name,
                fmt="image/png",
                transparent=True,
                overlay=True,
                control=True,
                show=False
            ).add_to(m)

        folium.LayerControl(collapsed=False).add_to(m)
        st_folium(m, width="100%", height=650)

    # Tab 4: Dashboard
    with tabs[3]:
        if 'mined_data' in st.session_state:
            df = st.session_state['mined_data']
            c1, c2, c3, c4 = st.columns(4)
            with c1:
                st.markdown(f"<div class='metric-card'><h3>TOTAL</h3><h1>{len(df)}</h1></div>", unsafe_allow_html=True)
            with c2:
                formados = len(df[df['Status'].str.contains('Formado', na=False)])
                st.markdown(f"<div class='metric-card'><h3>FORMADOS</h3><h1>{formados}</h1></div>", unsafe_allow_html=True)
            with c3:
                analise = len(df[df['Status'].str.contains('Análise', na=False)])
                st.markdown(f"<div class='metric-card'><h3>EM ANÁLISE</h3><h1>{analise}</h1></div>", unsafe_allow_html=True)
            with c4:
                # Mock Geo coverage
                geo_rate = int(len(df[df['Geo'] == 'Sim'])/len(df)*100) if len(df) > 0 else 0
                st.markdown(f"<div class='metric-card'><h3>GEO-DATA</h3><h1>{geo_rate}%</h1></div>", unsafe_allow_html=True)
            
            st.divider()
            col_chart1, col_chart2 = st.columns(2)
            with col_chart1:
                st.subheader("Distribuição por Status")
                status_counts = df['Status'].value_counts()
                st.bar_chart(status_counts)
            with col_chart2:
                st.subheader("Maiores Empreendedores")
                top_clients = df['Cliente'].value_counts().head(5)
                st.bar_chart(top_clients)
        else:
            st.warning("Aguardando mineração de dados para gerar insights.")

if __name__ == "__main__":
    main()

if __name__ == "__main__":
    main()
