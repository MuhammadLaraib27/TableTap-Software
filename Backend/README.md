WORKFLOW
1. Customer QR scan kare → URL khule: /t/{table_token}
2. Frontend: GET /menu → categories + items dikhaye
3. Customer cart bana le (frontend mein, backend ko pata nahi)
4. "Place order" dabaye → POST /orders (table_token + items)
5. Backend: validate → DB transaction → order save → order_id wapas
6. Customer: GET /orders/{id} se status dekhe (har 5 sec)
7. Kitchen: GET /kitchen/orders se naye orders dekhe
8. Kitchen: PATCH /orders/{id}/status → preparing → ready → served

APIs (total 6, 5 core + login)
#	Endpoint                          Kaun	            Kaam
1	GET /menu?table_token=	        Customer	    Menu + table validate
2	POST /orders	                Customer	    Order place
3	GET /orders/{id}	            Customer	    Status check
4	POST /auth/login	            Staff	        JWT token
5	GET /kitchen/orders?status=     Staff	        Kitchen list
6	PATCH /orders/{id}/status	    Staff	        Status update


Folder structure of Backend

restaurant-backend/
├── app/
│   ├── main.py # FastAPI app, routers yahan jurte hain
|   |── __init__.py
│   ├── core/
|   |   |── __init__.py
│   │   ├── config.py      # .env se settings padhna
│   │   ├── database.py    # engine, session
│   │   └── security.py    # password hash, JWT
│   ├── models.py          # SQLAlchemy tables
│   ├── schemas.py         # Pydantic (request/response shapes)
│   ├── dependencies.py    # get_db, get_current_staff
│   ├── routers/
|   |   |── __init__.py
│   │   ├── menu.py
│   │   ├── orders.py
│   │   ├── auth.py
│   │   └── kitchen.py
│   └── services/
|   ├── |── __init__.py
│       └── order_service.py   # POST /orders ka asli logic
├── scripts/
│   └── seed.py
├── tests/
├── .env
├── .env.example
├── .gitignore
├── README.md
└── requirements.txt