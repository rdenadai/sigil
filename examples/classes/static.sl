class Authentication:
    const secret_key: string = 's3cr3t'  # Static member belongs to the class.
    pub token_expiry: int32 = 3600

    static fn generate_token(user_id: int32) -> string:  # Called through the class name.
        return `generated_token_for_{user_id.to_string()}`

fn main() -> none:
    let expiry: int32 = Authentication.token_expiry
    let token: string = Authentication.generate_token(42)
