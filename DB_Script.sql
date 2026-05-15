-- ==========================================
-- TalkMoni-AI - Schéma de base de données MVP
-- PostgreSQL 15+
-- ==========================================
-- Nettoyage préalable (uniquement pour le développement)
DROP TABLE IF EXISTS offre CASCADE;
DROP TABLE IF EXISTS score CASCADE;
DROP TABLE IF EXISTS transaction CASCADE;
DROP TABLE IF EXISTS document CASCADE;
DROP TABLE IF EXISTS message CASCADE;
DROP TABLE IF EXISTS conversation CASCADE;
DROP TABLE IF EXISTS utilisateur CASCADE;
DROP TABLE IF EXISTS institution CASCADE;

-- ==========================================
-- 1. Institution financière
-- ==========================================
CREATE TABLE institution (
                             id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                             nom VARCHAR(255) NOT NULL,
                             type VARCHAR(50) NOT NULL CHECK (type IN ('microfinance', 'banque', 'assurance')),
                             configuration JSONB DEFAULT '{}',
                             created_at TIMESTAMPTZ DEFAULT now()
);

-- Institution fictive pour la démo
INSERT INTO institution (id, nom, type, configuration) VALUES
    ('a0000000-0000-0000-0000-000000000001', 'MicroFin Mboppi', 'microfinance', '{"taux_interet": 5.5, "devise": "XAF", "duree_max_mois": 12}');

-- ==========================================
-- 2. Utilisateurs (prospects, clients, agents, managers)
-- ==========================================
CREATE TABLE utilisateur (
                             id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                             telephone VARCHAR(20) UNIQUE NOT NULL,
                             nom_complet VARCHAR(255),
                             role VARCHAR(20) NOT NULL CHECK (role IN ('prospect', 'client', 'agent', 'manager')),
                             langue VARCHAR(10) DEFAULT 'fr' CHECK (langue IN ('fr', 'en', 'pidgin')),
                             institution_id UUID REFERENCES institution(id),
                             created_at TIMESTAMPTZ DEFAULT now()
);

-- Utilisateurs de démonstration
INSERT INTO utilisateur (id, telephone, nom_complet, role, langue, institution_id) VALUES
                                                                                       ('b0000000-0000-0000-0000-000000000001', '+237670010101', 'Marie Ngono', 'prospect', 'fr', 'a0000000-0000-0000-0000-000000000001'),
                                                                                       ('b0000000-0000-0000-0000-000000000002', '+237670010202', 'Jean Kamdem', 'agent', 'fr', 'a0000000-0000-0000-0000-000000000001'),
                                                                                       ('b0000000-0000-0000-0000-000000000003', '+237670010303', 'Mme Ndongo', 'manager', 'fr', 'a0000000-0000-0000-0000-000000000001');

-- ==========================================
-- 3. Conversations
-- ==========================================
CREATE TABLE conversation (
                              id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                              utilisateur_id UUID NOT NULL REFERENCES utilisateur(id),
                              agent_type VARCHAR(20) NOT NULL CHECK (agent_type IN ('ProspectBot', 'FinAdvisor', 'InsightManager')),
                              statut VARCHAR(20) DEFAULT 'active' CHECK (statut IN ('active', 'closed')),
                              demarree TIMESTAMPTZ DEFAULT now(),
                              cloturee TIMESTAMPTZ
);

-- ==========================================
-- 4. Messages de la conversation
-- ==========================================
CREATE TABLE message (
                         id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                         conversation_id UUID NOT NULL REFERENCES conversation(id) ON DELETE CASCADE,
                         emetteur VARCHAR(10) NOT NULL CHECK (emetteur IN ('user', 'agent')),
                         contenu TEXT NOT NULL,
                         type_message VARCHAR(20) DEFAULT 'text' CHECK (type_message IN ('text', 'image', 'offer', 'score', 'system')),
                         timestamp TIMESTAMPTZ DEFAULT now()
);

-- ==========================================
-- 5. Documents soumis par les utilisateurs
-- ==========================================
CREATE TABLE document (
                          id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                          utilisateur_id UUID NOT NULL REFERENCES utilisateur(id),
                          url_fichier VARCHAR(500) NOT NULL,
                          type_document VARCHAR(30) CHECK (type_document IN ('mobile_money_screenshot', 'carnet_page', 'carte_identite')),
                          statut_ocr VARCHAR(20) DEFAULT 'en_attente' CHECK (statut_ocr IN ('en_attente', 'traite', 'erreur')),
                          ocr_texte_brut TEXT,
                          created_at TIMESTAMPTZ DEFAULT now()
);

-- ==========================================
-- 6. Transactions extraites des documents
-- ==========================================
CREATE TABLE transaction (
                             id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                             document_id UUID NOT NULL REFERENCES document(id) ON DELETE CASCADE,
                             type_transaction VARCHAR(10) CHECK (type_transaction IN ('entrée', 'sortie')),
                             montant NUMERIC(12,2) NOT NULL,
                             devise VARCHAR(3) DEFAULT 'XAF',
                             date_transaction DATE NOT NULL,
                             contrepartie VARCHAR(100),
                             note TEXT
);

-- ==========================================
-- 7. Score de crédit
-- ==========================================
CREATE TABLE score (
                       id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                       utilisateur_id UUID NOT NULL REFERENCES utilisateur(id),
                       valeur INTEGER NOT NULL CHECK (valeur BETWEEN 0 AND 100),
                       profil_risque VARCHAR(20) CHECK (profil_risque IN ('faible', 'moyen', 'élevé')),
                       raisons JSONB,
                       calcule_le TIMESTAMPTZ DEFAULT now()
);

-- ==========================================
-- 8. Offres de produits financiers
-- ==========================================
CREATE TABLE offre (
                       id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                       utilisateur_id UUID NOT NULL REFERENCES utilisateur(id),
                       score_id UUID REFERENCES score(id),
                       type_offre VARCHAR(50) NOT NULL,
                       montant_max NUMERIC(12,2),
                       conditions TEXT,
                       statut VARCHAR(20) DEFAULT 'proposée' CHECK (statut IN ('proposée', 'acceptée', 'refusée', 'expirée')),
                       cree_le TIMESTAMPTZ DEFAULT now()
);

-- ==========================================
-- Indexes pour les performances du MVP
-- ==========================================
CREATE INDEX idx_conversation_user ON conversation(utilisateur_id);
CREATE INDEX idx_message_conversation ON message(conversation_id);
CREATE INDEX idx_message_timestamp ON message(timestamp);
CREATE INDEX idx_document_user ON document(utilisateur_id);
CREATE INDEX idx_document_statut ON document(statut_ocr);
CREATE INDEX idx_transaction_document ON transaction(document_id);
CREATE INDEX idx_score_user ON score(utilisateur_id);
CREATE INDEX idx_offre_user ON offre(utilisateur_id);

-- ==========================================
-- Données de démonstration optionnelles
-- pour le parcours Marie "Mboppi"
-- ==========================================
-- Conversation initiale
INSERT INTO conversation (id, utilisateur_id, agent_type, statut) VALUES
    ('c0000000-0000-0000-0000-000000000001', 'b0000000-0000-0000-0000-000000000001', 'ProspectBot', 'active');

-- Échanges de qualification
INSERT INTO message (conversation_id, emetteur, contenu, type_message) VALUES
                                                                           ('c0000000-0000-0000-0000-000000000001', 'agent', 'Bonjour Marie ! Bienvenue chez TalkMoni. Quelle est votre activité principale ?', 'text'),
                                                                           ('c0000000-0000-0000-0000-000000000001', 'user', 'Je vends des pagnes au marché Mboppi', 'text'),
                                                                           ('c0000000-0000-0000-0000-000000000001', 'agent', 'Super ! Pour mieux vous connaître, pourriez-vous partager une capture d''écran de vos transactions Mobile Money ?', 'text');

-- Document soumis (fictif, juste pour cohérence)
INSERT INTO document (id, utilisateur_id, url_fichier, type_document, statut_ocr) VALUES
    ('d0000000-0000-0000-0000-000000000001', 'b0000000-0000-0000-0000-000000000001', 'https://storage.talkmoni.ai/demo/marie_sms_orange.png', 'mobile_money_screenshot', 'traite');

-- Transactions simulées
INSERT INTO transaction (document_id, type_transaction, montant, devise, date_transaction, contrepartie) VALUES
                                                                                                             ('d0000000-0000-0000-0000-000000000001', 'entrée', 50000, 'XAF', '2026-05-10', 'Client pagne'),
                                                                                                             ('d0000000-0000-0000-0000-000000000001', 'entrée', 35000, 'XAF', '2026-05-11', 'Client basin'),
                                                                                                             ('d0000000-0000-0000-0000-000000000001', 'entrée', 80000, 'XAF', '2026-05-13', 'Ami dépôt'),
                                                                                                             ('d0000000-0000-0000-0000-000000000001', 'sortie', 20000, 'XAF', '2026-05-12', 'Fournisseur wax');

-- Score calculé
INSERT INTO score (utilisateur_id, valeur, profil_risque, raisons) VALUES
    ('b0000000-0000-0000-0000-000000000001', 72, 'faible', '{"regularite": "bonne", "revenu_moyen_mensuel": 165000, "ratio_depenses": 0.15}');

-- Offre proposée
INSERT INTO offre (utilisateur_id, score_id, type_offre, montant_max, conditions, statut) VALUES
    ('b0000000-0000-0000-0000-000000000001', (SELECT id FROM score WHERE utilisateur_id = 'b0000000-0000-0000-0000-000000000001' LIMIT 1), 'micro-credit', 200000, 'Taux 5.5% sur 6 mois, prélèvement automatique via Mobile Money', 'proposée');