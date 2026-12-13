export type UserRole = "user" | "admin";

export type KycStatus =
  | "pending"
  | "processing"
  | "under_review"
  | "approved"
  | "rejected";

export type DocumentType = "id_front" | "id_back" | "selfie";

export interface User {
  id: string;
  email: string;
  full_name: string | null;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface KycDocument {
  id: string;
  submission_id: string;
  doc_type: DocumentType;
  storage_key: string;
  mime_type: string;
  sha256_hash: string | null;
  is_encrypted: boolean;
  created_at: string;
}

export interface KycSubmission {
  id: string;
  user_id: string;
  status: KycStatus;
  confidence_score: number | null;
  review_notes: string | null;
  document_expiry_date?: string | null;
  extracted_data?: {
    expiry_date?: string | null;
    parsed_expiration_date?: string | null;
    is_expired?: boolean;
    [key: string]: unknown;
  } | null;
  documents: KycDocument[];
  created_at: string;
  updated_at: string;
  documents: KycDocument[];
}

export interface ExtractedIdentityData {
  source: string;
  mrz_checksum_valid: boolean | null;
  document_type: string | null;
  issuing_country: string | null;
  document_number: string | null;
  last_name: string | null;
  first_name: string | null;
  birth_date: string | null;
  expiry_date: string | null;
  sex: string | null;
  nationality: string | null;
}

export interface KycSubmission {
  id: string;
  user_id: string;
  status: KycStatus;
  confidence_score: number | null;
  liveness_score: number | null;
  extracted_data: ExtractedIdentityData | null;
  review_notes: string | null;
  created_at: string;
  updated_at: string;
  documents: KycDocument[];
}
