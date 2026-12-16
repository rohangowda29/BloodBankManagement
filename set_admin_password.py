
from getpass import getpass
import mysql.connector
from werkzeug.security import generate_password_hash
from config import DB_CONFIG

email = "admin@bloodbank.com"

password = getpass("Enter a new admin password: ")
confirm_password = getpass("Confirm your password: ")

if len(password) < 8:
    print("Password must contain at least 8 characters.")

elif password != confirm_password:
    print("Passwords do not match.")

else:
    connection = None
    cursor = None

    try:
        connection = mysql.connector.connect(**DB_CONFIG)
        cursor = connection.cursor()

        password_hash = generate_password_hash(password)

        cursor.execute(
            "UPDATE admins SET password_hash = %s WHERE email = %s",
            (password_hash, email)
        )

        connection.commit()

        if cursor.rowcount > 0:
            print("Admin password updated successfully!")
        else:
            print("Admin account not found.")

    except mysql.connector.Error as error:
        print("Database error:", error)

    finally:
        if cursor:
            cursor.close()
        if connection and connection.is_connected():
            connection.close()
